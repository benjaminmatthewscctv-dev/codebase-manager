package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Collections
import java.util.concurrent.Executors

/** Choosing a route, with the PC's answers made up: which is chosen, how long it takes, and what is kept. */
class RouteChoiceTest {
    private val pool = Executors.newCachedThreadPool()
    private val pin = "ab".repeat(32)
    private val paired = Pairing("http://100.101.188.108:8766", "good-token")

    private val tailscale = "http://100.101.188.108:8766"
    private val lanA = "https://192.168.1.32:8768"
    private val lanB = "https://10.66.66.1:8768"
    private val lanC = "https://laptop-r4uvue36.local:8768"
    private val web = "https://example.com/dispatch"

    private val listJson =
        """{"host":"LAPTOP-R4UVUE36","routes":[
            {"kind":"tailscale","urls":["$tailscale"]},
            {"kind":"lan","urls":["$lanA","$lanB","$lanC"],"cert_sha256":"$pin"},
            {"kind":"web","urls":["$web"]}]}"""
    private val table = Routes.parse(JSONObject(listJson))!!

    /** What each address does when asked: how long it takes, and what it says (null: it never answers). */
    private class Answer(val afterMs: Long, val reply: Api.Reply?)

    private val asked = Collections.synchronizedList(ArrayList<Pairing>())
    private val limits = Collections.synchronizedMap(HashMap<String, Int>())

    private fun ok(afterMs: Long = 20, body: String = listJson) = Answer(afterMs, Api.Reply(200, body))

    private fun says(code: Int, afterMs: Long = 20) = Answer(afterMs, Api.Reply(code, "{}"))

    private val silent = Answer(0, null)

    private val notThePc = Answer(20, Api.Reply(0, "", fault = Api.Fault.NOT_TRUSTED))

    private fun chooser(answers: Map<String, Answer>) = RouteChoice(pool) { to, ms, call ->
        asked.add(to)
        limits[to.baseUrl] = ms
        val answer = answers[to.baseUrl] ?: silent
        val began = System.nanoTime()
        val wait = if (answer.reply == null) ms.toLong() else answer.afterMs
        // Like a real request: it ends at its answer, at its time limit, or when the chooser gives it up.
        while ((System.nanoTime() - began) / 1_000_000 < wait && !call.cancelled) Thread.sleep(5)
        if (answer.reply == null || call.cancelled) Api.Reply(0, "", fault = Api.Fault.NO_ANSWER) else answer.reply
    }

    private fun <T> timed(block: () -> T): Pair<T, Long> {
        val began = System.nanoTime()
        val got = block()
        return got to (System.nanoTime() - began) / 1_000_000
    }

    private fun verdicts(r: RouteChoice.Result): Map<String, Routes.Verdict> = r.tried.associate { it.route.url to it.verdict }

    @After
    fun stop() {
        pool.shutdownNow()
    }

    @Test
    fun atHomeTheHomeNetworkIsChosenAtOnceThoughMostOfItsAddressesAreDead() {
        val (r, ms) = timed { chooser(mapOf(lanB to ok(60), tailscale to ok(10))).choose(paired, table, true, null) }
        assertEquals(lanB, r.route!!.url)
        assertEquals(Routes.Kind.LAN, r.route!!.kind)
        // Asked together: nobody waited a second and a half for each dead address in turn.
        assertTrue("took $ms ms", ms < 1000)
        assertFalse(r.refused)
        assertFalse(r.single)
        // The website is not asked while something better works.
        assertFalse(asked.any { it.baseUrl == web })
        // Each home address was held to the pin; the tailnet address has none.
        assertTrue(asked.filter { it.baseUrl.startsWith("https://") }.all { it.pin == pin })
        assertNull(asked.first { it.baseUrl == tailscale }.pin)
        assertTrue(asked.all { it.token == "good-token" })
        assertEquals(RouteChoice.LAN_MS, limits[lanA])
        assertEquals(RouteChoice.OTHER_MS, limits[tailscale])
    }

    @Test
    fun awayFromWifiTheHomeNetworkIsNotAskedAtAll() {
        val r = chooser(mapOf(lanA to ok(), tailscale to ok())).choose(paired, table, false, null)
        assertEquals(tailscale, r.route!!.url)
        assertFalse(asked.any { it.baseUrl.startsWith("https://") })
        assertEquals(Routes.Verdict.SKIPPED, verdicts(r)[lanA])
        assertEquals(Routes.Verdict.WORKS, verdicts(r)[tailscale])
    }

    @Test
    fun onSomeoneElsesWifiTailscaleIsUsedAfterTheHomeAddressesHaveHadTheirTime() {
        val (r, ms) = timed { chooser(mapOf(tailscale to ok(10))).choose(paired, table, true, null) }
        assertEquals(tailscale, r.route!!.url)
        // The home addresses get about a second and a half, together, and Tailscale's answer is already there.
        assertTrue("took $ms ms", ms in 1400..2600)
        assertEquals(Routes.Verdict.NO_ANSWER, verdicts(r)[lanA])
        assertEquals(Routes.Verdict.NO_ANSWER, verdicts(r)[lanC])
    }

    @Test
    fun anotherMachineAtAHomeAddressIsNotThePc() {
        val r = chooser(mapOf(lanA to notThePc, lanB to notThePc, lanC to notThePc, tailscale to ok())).choose(paired, table, true, null)
        assertEquals(tailscale, r.route!!.url)
        assertEquals(Routes.Verdict.NOT_TRUSTED, verdicts(r)[lanA])
    }

    @Test
    fun theWebsiteIsAskedOnlyWhenNothingElseWorks() {
        val r = chooser(mapOf(lanA to notThePc, lanB to notThePc, lanC to notThePc, tailscale to says(0), web to ok()))
            .choose(paired, table, true, null)
        assertEquals(web, r.route!!.url)
        assertEquals(Routes.Kind.WEB, r.route!!.kind)
        assertEquals(web, asked.last().baseUrl)
        assertNull(asked.last().pin)
    }

    @Test
    fun theRouteThatWorkedLastKeepsWinningOverAnotherOfItsKind() {
        // Both home addresses work and the other one is quicker. Without a preference they would take turns.
        val answers = mapOf(lanA to ok(10), lanB to ok(120), tailscale to ok(10))
        repeat(3) { assertEquals(lanB, chooser(answers).choose(paired, table, true, lanB).route!!.url) }
        assertEquals(lanA, chooser(answers).choose(paired, table, true, null).route!!.url)
        // When the one that worked last is gone, the other is taken after a short wait, not a full time limit.
        val (r, ms) = timed { chooser(mapOf(lanA to ok(10), tailscale to ok(10))).choose(paired, table, true, lanB) }
        assertEquals(lanA, r.route!!.url)
        assertTrue("took $ms ms", ms < 1000)
    }

    @Test
    fun aRouteThatWorkedLastDoesNotBeatABetterKind() {
        val r = chooser(mapOf(lanA to ok(200), tailscale to ok(10))).choose(paired, table, true, tailscale)
        assertEquals(lanA, r.route!!.url)
    }

    @Test
    fun thePcsAnswerBecomesTheListToKeep() {
        val newer = listJson.replace("192.168.1.32", "192.168.1.77").replace(pin, "cd".repeat(32))
        val r = chooser(mapOf(tailscale to ok(body = newer))).choose(paired, table, false, null)
        assertEquals("cd".repeat(32), r.table!!.pin)
        assertTrue(r.table!!.routes.any { it.url == "https://192.168.1.77:8768" })
        // The first list ever, over the paired address.
        val first = chooser(mapOf(tailscale to ok())).choose(paired, null, true, null)
        assertTrue(Routes.same(table, first.table))
        assertFalse(first.single)
        // An answer that is no list leaves what is held alone.
        val odd = chooser(mapOf(tailscale to ok(body = "<html>hello</html>"))).choose(paired, table, false, null)
        assertEquals(tailscale, odd.route!!.url)
        assertTrue(Routes.same(table, odd.table))
    }

    @Test
    fun aListThatArrivedOverTheHomeNetworkWasHeldToTheStoredPin() {
        val newer = listJson.replace(pin, "cd".repeat(32))
        val r = chooser(mapOf(lanA to ok(body = newer))).choose(paired, table, true, null)
        assertEquals(lanA, r.route!!.url)
        assertEquals(pin, asked.first { it.baseUrl == lanA }.pin)
        assertEquals("cd".repeat(32), r.table!!.pin)
    }

    @Test
    fun anOlderPcHasOnlyThePairedAddressAndIsUsedAsBefore() {
        val r = chooser(mapOf(tailscale to says(404))).choose(paired, null, true, null)
        assertEquals(tailscale, r.route!!.url)
        assertTrue(r.single)
        assertNull(r.table)
        assertEquals(1, asked.size)
        // One address, nothing to hurry for: the seven seconds it always had.
        assertEquals(RouteChoice.ALONE_MS, limits[tailscale])
    }

    @Test
    fun aPcThatNoLongerListsRoutesHasItsOldListDropped() {
        val r = chooser(mapOf(tailscale to says(404))).choose(paired, table, false, null)
        assertEquals(tailscale, r.route!!.url)
        assertTrue(r.single)
        assertNull(r.table)
    }

    @Test
    fun aNotFoundAnywhereButThePairedAddressIsNotThePc() {
        val moved = Pairing("http://100.99.99.99:8766", "good-token")
        val r = chooser(mapOf(tailscale to says(404), moved.baseUrl to says(0), web to says(404))).choose(moved, table, false, null)
        assertNull(r.route)
        assertEquals(Routes.Verdict.WRONG_REPLY, verdicts(r)[tailscale])
        assertEquals(Routes.Verdict.WRONG_REPLY, verdicts(r)[web])
        assertEquals(Routes.Verdict.NO_ANSWER, verdicts(r)["http://100.99.99.99:8766"])
        assertTrue(Routes.same(table, r.table))
    }

    @Test
    fun aRefusedTokenIsToldApartFromAnUnreachablePc() {
        val refused = chooser(mapOf(tailscale to says(401))).choose(paired, null, true, null)
        assertNull(refused.route)
        assertTrue(refused.refused)
        // Refused on one route but accepted on another: the other is used, and nothing is "unpaired".
        val mixed = chooser(mapOf(lanA to says(401), tailscale to ok())).choose(paired, table, true, null)
        assertEquals(tailscale, mixed.route!!.url)
        assertFalse(mixed.refused)
        // A website's own 401 is not the PC's word.
        val site = chooser(mapOf(tailscale to says(0), web to says(401))).choose(paired, table, false, null)
        assertNull(site.route)
        assertFalse(site.refused)
        assertEquals(Routes.Verdict.REFUSED, verdicts(site)[web])
        // Unless the website is the address the phone was paired with.
        val pairedSite = Pairing("https://example.com", "good-token")
        assertTrue(chooser(mapOf("https://example.com" to says(403))).choose(pairedSite, null, false, null).refused)
    }

    @Test
    fun whenNothingAnswersEveryRouteTriedIsNamed() {
        val (r, ms) = timed { chooser(mapOf(tailscale to says(0), web to says(500))).choose(paired, table, true, null) }
        assertNull(r.route)
        assertFalse(r.refused)
        assertEquals(
            mapOf(
                lanA to Routes.Verdict.NO_ANSWER, lanB to Routes.Verdict.NO_ANSWER, lanC to Routes.Verdict.NO_ANSWER,
                tailscale to Routes.Verdict.NO_ANSWER, web to Routes.Verdict.WRONG_REPLY,
            ),
            verdicts(r),
        )
        assertEquals(500, r.tried.first { it.route.url == web }.code)
        assertTrue("took $ms ms", ms < 3000)
        assertTrue(Routes.same(table, r.table))
    }

    @Test
    fun aChoiceCutShortChangesNothing() {
        Thread.currentThread().interrupt()
        val r = chooser(mapOf(tailscale to ok(500))).choose(paired, table, false, null)
        assertTrue(Thread.interrupted())        // and clears the flag for the tests that follow
        assertTrue(r.interrupted)
        assertNull(r.route)
        assertTrue(Routes.same(table, r.table))
    }
}
