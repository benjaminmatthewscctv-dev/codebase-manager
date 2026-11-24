package com.cyberdeck.dispatch

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The PC's route list: what is read from it, what is refused, the order of trying, and who may replace it. */
class RoutesTest {
    private val pin = "ab".repeat(32)
    private val otherPin = "cd".repeat(32)

    /** The reply as the contract shows it (cbm/remote.py, routes()). */
    private fun reply(pin: String? = this.pin): JSONObject = JSONObject(
        """{"host": "LAPTOP-R4UVUE36",
            "routes": [
             {"kind": "tailscale", "urls": ["http://100.101.188.108:8766"]},
             {"kind": "lan", "urls": ["https://192.168.1.32:8768", "https://10.66.66.1:8768", "https://LAPTOP-R4UVUE36.local:8768"]},
             {"kind": "web", "urls": ["https://example.com/dispatch"]}
            ]}"""
    ).also { if (pin != null) it.getJSONArray("routes").getJSONObject(1).put("cert_sha256", pin) }

    private fun table(): Routes.Table = Routes.parse(reply())!!

    private fun one(kind: String, url: String, pin: String? = this.pin): Routes.Table? {
        val entry = JSONObject().put("kind", kind).put("urls", JSONArray().put(url))
        if (kind == "lan" && pin != null) entry.put("cert_sha256", pin)
        return Routes.parse(JSONObject().put("routes", JSONArray().put(entry)))
    }

    private fun accepted(kind: String, url: String): Boolean = one(kind, url)!!.routes.isNotEmpty()

    private fun urls(routes: List<Routes.Route>): List<String> = routes.map { it.url }

    // ------------------------------------------------------------------ reading

    @Test
    fun readsThePcsReply() {
        val t = table()
        assertEquals("LAPTOP-R4UVUE36", t.host)
        assertEquals(pin, t.pin)
        assertEquals(
            listOf(
                "tailscale http://100.101.188.108:8766",
                "lan https://192.168.1.32:8768", "lan https://10.66.66.1:8768", "lan https://laptop-r4uvue36.local:8768",
                "web https://example.com/dispatch",
            ),
            t.routes.map { it.toString() },
        )
        val lan = t.routes[1]
        assertEquals("192.168.1.32:8768", lan.address)
        assertEquals(8768, lan.port)
        assertEquals("", lan.path)
        val web = t.routes[4]
        assertEquals("example.com", web.address)
        assertEquals(443, web.port)
        assertEquals("/dispatch", web.path)
    }

    @Test
    fun anyKindMayBeMissingAndUnknownKindsAreLeftOut() {
        val t = Routes.parse(
            JSONObject("""{"host":"PC","routes":[{"kind":"carrier-pigeon","urls":["https://example.org"]},
                {"kind":"tailscale","urls":["http://100.64.0.1:8766"]}, 7, null]}""")
        )!!
        assertEquals(listOf("http://100.64.0.1:8766"), urls(t.routes))
        assertNull(t.pin)
        assertTrue(Routes.parse(JSONObject("""{"host":"PC","routes":[]}"""))!!.routes.isEmpty())
    }

    @Test
    fun somethingThatIsNotARouteListIsNotRead() {
        assertNull(Routes.parse(null))
        assertNull(Routes.parse(JSONObject("""{"error":"not found"}""")))
        assertNull(Routes.parse(JSONObject("""{"routes":"lan"}""")))
    }

    @Test
    fun tailscaleMayBePlainHttpOnlyToATailnetAddress() {
        for (url in listOf("http://100.64.0.1:8766", "http://100.127.255.254:8766", "http://pc.tail1234.ts.net:8766",
            "https://pc.tail1234.ts.net", "http://[fd7a:115c:a1e0::1]:8766")) {
            assertTrue(url, accepted("tailscale", url))
        }
        for (url in listOf(
            "http://192.168.1.32:8766", "http://10.0.0.5:8766", "http://100.63.255.255:8766", "http://100.128.0.1:8766",
            "http://example.com:8766", "http://evil-ts.net:8766", "http://100.64.0.1.example.com:8766",
            "https://example.com", "https://192.168.1.32:8768",
            // an address not written the plain way could be read as another one by whatever resolves it
            "http://100.064.0.1:8766", "http://0x64.64.0.1:8766", "http://1681915905:8766",
            "http://100.64.0.1:8766/somewhere", "ftp://100.64.0.1", "//100.64.0.1:8766", "100.64.0.1:8766",
        )) {
            assertFalse(url, accepted("tailscale", url))
        }
    }

    @Test
    fun theHomeNetworkIsHttpsOnlyAndPrivateAddressesOnly() {
        for (url in listOf("https://192.168.1.32:8768", "https://10.66.66.1:8768", "https://172.16.0.9:8768",
            "https://172.31.255.1:8768", "https://LAPTOP-R4UVUE36.local:8768", "https://[fd12:3456:789a::1]:8768")) {
            assertTrue(url, accepted("lan", url))
        }
        for (url in listOf(
            "http://192.168.1.32:8768",                 // never plain http, whatever the PC says
            "http://192.168.1.32:8766", "ws://192.168.1.32:8768",
            // addresses a certificate authority could vouch for, where the pin would not be the whole check
            "https://example.com:8768", "https://8.8.8.8:8768", "https://172.32.0.1:8768", "https://192.169.1.1:8768",
            "https://100.101.188.108:8768", "https://local:8768", "https://evil.local.example.com:8768",
            "https://192.168.1.32:8768/x", "https://192.168.1.032:8768", "https://[2001:db8::1]:8768", "https://[fd::1]:8768",
        )) {
            assertFalse(url, accepted("lan", url))
        }
    }

    @Test
    fun homeRoutesWithoutAProperPinAreDropped() {
        for (bad in listOf(null, "", "ab".repeat(31), "ab".repeat(33), "zz".repeat(32), pin.dropLast(1) + " ", "sha256:" + pin.drop(7))) {
            val t = Routes.parse(reply(bad))!!
            assertNull(bad, t.pin)
            assertTrue(bad, t.routes.none { it.kind == Routes.Kind.LAN })
            assertEquals(2, t.routes.size)      // the others are untouched
        }
        // Capitals are the same digits.
        assertEquals(pin, Routes.parse(reply(pin.uppercase()))!!.pin)
        // A pin with no address that passes is no pin at all.
        assertNull(one("lan", "http://192.168.1.32:8768")!!.pin)
    }

    @Test
    fun onlyTheFirstEntryOfAKindCountsSoThereIsOnePin() {
        val t = Routes.parse(
            JSONObject().put(
                "routes",
                JSONArray()
                    .put(JSONObject().put("kind", "lan").put("urls", JSONArray().put("https://192.168.1.32:8768")).put("cert_sha256", pin))
                    .put(JSONObject().put("kind", "lan").put("urls", JSONArray().put("https://192.168.1.99:8768")).put("cert_sha256", otherPin)),
            )
        )!!
        assertEquals(pin, t.pin)
        assertEquals(listOf("https://192.168.1.32:8768"), urls(t.routes))
    }

    @Test
    fun theWebsiteIsHttpsAndMayLiveInAFolder() {
        for (url in listOf("https://example.com", "https://example.com/", "https://example.com/dispatch", "https://example.com:8443/a/b/")) {
            assertTrue(url, accepted("web", url))
        }
        assertEquals("https://example.com:8443/a/b", one("web", "https://example.com:8443/a/b/")!!.routes[0].url)
        assertEquals("https://example.com", one("web", "https://EXAMPLE.com:443/")!!.routes[0].url)
        for (url in listOf(
            "http://example.com", "https://user:pw@example.com", "https://example.com/?t=1", "https://example.com/#x",
            "https://example.com/a/../b", "https://example.com/a b", "https://", "https:///dispatch", "javascript:alert(1)",
            "https://example.com/" + "a".repeat(200),
        )) {
            assertFalse(url, accepted("web", url))
        }
    }

    @Test
    fun whatIsStoredIsReadBackTheSame() {
        val t = table()
        val again = Routes.parse(JSONObject(Routes.write(t)))!!
        assertTrue(Routes.same(t, again))
        assertEquals(t.routes.toSet(), again.routes.toSet())
        assertEquals(t.routes.size, again.routes.size)
        assertEquals(t.pin, again.pin)
        assertEquals(t.host, again.host)
        assertFalse(Routes.same(t, Routes.parse(reply(otherPin))))
        assertFalse(Routes.same(t, null))
        assertTrue(Routes.same(null, null))
        // A stored list that was tampered with is checked like any other: the http address does not come back.
        val spoiled = Routes.write(t).replace("https://192.168.1.32:8768", "http://192.168.1.32:8768")
        assertFalse(urls(Routes.parse(JSONObject(spoiled))!!.routes).any { it.startsWith("http://192") })
    }

    @Test
    fun thePairedAddressIsARouteOfItsOwn() {
        assertEquals("tailscale http://100.101.188.108:8766", Routes.paired("http://100.101.188.108:8766").toString())
        assertEquals("tailscale http://pc.tail1234.ts.net:8766", Routes.paired("http://PC.tail1234.ts.net:8766").toString())
        assertEquals("tailscale https://pc.tail1234.ts.net", Routes.paired("https://pc.tail1234.ts.net").toString())
        assertEquals("web https://example.com", Routes.paired("https://example.com").toString())
        // PairLink never stores such a pairing; if one were there, it would not be used.
        assertNull(Routes.paired("http://192.168.1.32:8766"))
        assertNull(Routes.paired("not a url"))
    }

    // ------------------------------------------------------------------ the pin

    @Test
    fun aCertificateIsThePinnedOneOnlyIfItsHashIsThePin() {
        val der = byteArrayOf(1, 2, 3)
        val hash = Routes.sha256(der)
        assertEquals("039058c6f2c0cb492c533b0a4d14ef77cc0f78abccced5287d84a1a2011cfb81", hash)
        assertTrue(Routes.pinMatches(hash, der))
        assertTrue(Routes.pinMatches(hash.uppercase(), der))
        assertFalse(Routes.pinMatches(hash, byteArrayOf(1, 2, 4)))
        assertFalse(Routes.pinMatches(hash, ByteArray(0)))
        assertFalse(Routes.pinMatches(hash, null))
        assertFalse(Routes.pinMatches(null, der))
        assertFalse(Routes.pinMatches("", der))
        assertFalse(Routes.pinMatches(hash.dropLast(2), der))
    }

    // ------------------------------------------------------------------ the order of trying

    @Test
    fun homeFirstThenTailscaleThenTheWebsite() {
        val paired = Routes.paired("http://100.101.188.108:8766")
        assertEquals(
            listOf("https://192.168.1.32:8768", "https://10.66.66.1:8768", "https://laptop-r4uvue36.local:8768",
                "http://100.101.188.108:8766", "https://example.com/dispatch"),
            urls(Routes.candidates(table(), paired, onLocalNet = true, last = null)),
        )
    }

    @Test
    fun homeIsTriedOnlyOnWifiOrEthernet() {
        val paired = Routes.paired("http://100.101.188.108:8766")
        assertEquals(
            listOf("http://100.101.188.108:8766", "https://example.com/dispatch"),
            urls(Routes.candidates(table(), paired, onLocalNet = false, last = null)),
        )
    }

    @Test
    fun theRouteThatWorkedLastIsFirstOfItsKindButNeverJumpsTheOrderOfKinds() {
        val paired = Routes.paired("http://100.101.188.108:8766")
        val c = urls(Routes.candidates(table(), paired, true, "https://10.66.66.1:8768"))
        assertEquals("https://10.66.66.1:8768", c[0])
        assertEquals("https://192.168.1.32:8768", c[1])
        // Tailscale worked last, and the phone is now at home: home is still tried first.
        assertEquals("https://192.168.1.32:8768", urls(Routes.candidates(table(), paired, true, "http://100.101.188.108:8766"))[0])
    }

    @Test
    fun thePairedAddressIsAlwaysAmongThem() {
        val paired = Routes.paired("http://100.99.99.99:8766")       // the PC's tailnet address has changed since
        assertEquals(listOf("http://100.99.99.99:8766"), urls(Routes.candidates(null, paired, true, null)))
        assertEquals(
            listOf("http://100.101.188.108:8766", "http://100.99.99.99:8766", "https://example.com/dispatch"),
            urls(Routes.candidates(table(), paired, false, null)),
        )
        // Listed by the PC as well: tried once.
        val same = Routes.paired("http://100.101.188.108:8766")
        assertEquals(1, Routes.candidates(table(), same, false, null).count { it.url == "http://100.101.188.108:8766" })
        // A pairing made with a website's address stands with the websites, after Tailscale.
        val site = Routes.paired("https://pc.example.org")
        assertEquals("https://pc.example.org", urls(Routes.candidates(table(), site, false, null)).last())
    }

    @Test
    fun aRequestForAHomeRouteCarriesThePinAndNoOtherDoes() {
        val t = table()
        val paired = Pairing("http://100.101.188.108:8766", "good-token")
        val lan = Routes.target(paired, t.routes[1], t)
        assertEquals("https://192.168.1.32:8768", lan.baseUrl)
        assertEquals("good-token", lan.token)
        assertEquals(pin, lan.pin)
        assertNull(Routes.target(paired, t.routes[0], t).pin)
        assertNull(Routes.target(paired, t.routes[4], t).pin)
    }

    // ------------------------------------------------------------------ who may replace the list

    @Test
    fun aListIsTakenOnlyFromACheckedRoute() {
        val t = table()
        val (tailscale, lan, web) = Triple(t.routes[0], t.routes[1], t.routes[4])
        assertTrue(Routes.mayStore(tailscale, null, t))
        assertTrue(Routes.mayStore(tailscale, null, null))           // the first list, over the paired address
        assertTrue(Routes.mayStore(web, null, t))
        // The home network: only a connection that was held to the pin stored right now.
        assertTrue(Routes.mayStore(lan, pin, t))
        assertFalse(Routes.mayStore(lan, otherPin, t))
        assertFalse(Routes.mayStore(lan, null, t))
        assertFalse(Routes.mayStore(lan, pin, null))
        assertFalse(Routes.mayStore(lan, pin, Routes.parse(reply(otherPin))))
        assertFalse(Routes.mayStore(lan, "", t))
    }

    @Test
    fun theTokenNeverGoesOverPlainHttpOutsideTheTailnet() {
        assertTrue(Routes.mayCarryToken("http", "100.101.188.108"))
        assertTrue(Routes.mayCarryToken("HTTP", "pc.tail1234.ts.net"))
        assertTrue(Routes.mayCarryToken("https", "192.168.1.32"))
        assertTrue(Routes.mayCarryToken("https", "example.com"))
        for (host in listOf("192.168.1.32", "10.0.0.5", "127.0.0.1", "localhost", "example.com", "100.63.0.1", "100.128.0.1", "100.064.0.1")) {
            assertFalse(host, Routes.mayCarryToken("http", host))
        }
        assertFalse(Routes.mayCarryToken("http", null))
        assertFalse(Routes.mayCarryToken("https", ""))
        assertFalse(Routes.mayCarryToken("ftp", "100.101.188.108"))
        assertFalse(Routes.mayCarryToken(null, "100.101.188.108"))
    }

    @Test
    fun aTailnetAddressIsWrittenThePlainWay() {
        assertEquals(listOf(100, 64, 0, 1), PairLink.quad("100.64.0.1"))
        assertEquals(listOf(0, 0, 0, 0), PairLink.quad("0.0.0.0"))
        for (bad in listOf("100.064.0.1", "100.+64.0.1", "100.64.0", "100.64.0.1.2", "100.64.0.256", "100.64.0.-1", "100.64.0.1 ", "1e2.64.0.1", "")) {
            assertNull(bad, PairLink.quad(bad))
            assertFalse(bad, PairLink.isTailnet(bad))
        }
    }

    // ------------------------------------------------------------------ the page

    @Test
    fun aPageIsThePcsOnlyAtAVerifiedAddress() {
        val t = table()
        val (tailscale, lan, web) = Triple(t.routes[0], t.routes[1], t.routes[4])
        val verified = listOf(lan)
        assertEquals(lan, Routes.pageRoute(verified, "https", "192.168.1.32", 8768))
        assertEquals(lan, Routes.pageRoute(verified, "HTTPS", "192.168.1.32", 8768))
        // Stored is not verified: the other routes have not been used in this run of the app.
        assertNull(Routes.pageRoute(verified, "http", "100.101.188.108", 8766))
        assertNull(Routes.pageRoute(verified, "https", "10.66.66.1", 8768))
        assertNull(Routes.pageRoute(verified, "https", "example.com", -1))
        // Same host is not same origin.
        assertNull(Routes.pageRoute(verified, "http", "192.168.1.32", 8768))
        assertNull(Routes.pageRoute(verified, "https", "192.168.1.32", 8769))
        assertNull(Routes.pageRoute(verified, "https", "192.168.1.32", -1))
        assertNull(Routes.pageRoute(verified, "https", "192.168.1.32.example.com", 8768))
        assertNull(Routes.pageRoute(verified, null, "192.168.1.32", 8768))
        assertNull(Routes.pageRoute(verified, "https", null, 8768))
        assertNull(Routes.pageRoute(emptyList(), "https", "192.168.1.32", 8768))
        // Any verified route, not only the one in use.
        val both = listOf(lan, tailscale, web)
        assertEquals(tailscale, Routes.pageRoute(both, "http", "100.101.188.108", 8766))
        assertEquals(web, Routes.pageRoute(both, "https", "example.com", -1))
        assertEquals(web, Routes.pageRoute(both, "https", "EXAMPLE.com", 443))
    }

    @Test
    fun aWebsiteRouteCoversItsOwnFolderOnly() {
        val web = table().routes[4]
        assertTrue(web.holds("/dispatch"))
        assertTrue(web.holds("/dispatch/"))
        assertTrue(web.holds("/dispatch/api/state"))
        assertFalse(web.holds("/dispatcher"))
        assertFalse(web.holds("/"))
        assertFalse(web.holds(null))
        assertTrue(web.isApp("/dispatch"))
        assertTrue(web.isApp("/dispatch/"))
        assertTrue(web.isApp("/dispatch/index.html"))
        assertFalse(web.isApp("/dispatch/media/take.mp4"))
        assertFalse(web.isApp("/index.html"))
        val lan = table().routes[1]
        assertTrue(lan.holds("/anything"))
        assertTrue(lan.isApp(""))
        assertTrue(lan.isApp(null))
        assertTrue(lan.isApp("/"))
        assertTrue(lan.isApp("/index.html"))
        assertFalse(lan.isApp("/media/take.mp4"))
    }

    @Test
    fun thePcOnAnotherPortCountsOverHttpsAndOverHttpOnlyAtItsTailnetAddress() {
        val t = table()
        val (tailscale, lan) = t.routes[0] to t.routes[1]
        // On Tailscale: Studio's media on :8200 over plain http, as before.
        assertTrue(Routes.onPc(listOf(tailscale), "http", "100.101.188.108"))
        assertTrue(Routes.onPc(listOf(tailscale), "https", "100.101.188.108"))
        assertFalse(Routes.onPc(listOf(tailscale), "http", "192.168.1.32"))
        // On the home network: https only. Plain http to a home address is never the PC.
        assertTrue(Routes.onPc(listOf(lan), "https", "192.168.1.32"))
        assertFalse(Routes.onPc(listOf(lan), "http", "192.168.1.32"))
        assertFalse(Routes.onPc(listOf(lan), "http", "100.101.188.108"))
        assertFalse(Routes.onPc(listOf(lan, tailscale), "http", "192.168.1.32"))
        assertFalse(Routes.onPc(listOf(lan), "ftp", "192.168.1.32"))
        assertFalse(Routes.onPc(emptyList(), "https", "192.168.1.32"))
    }

    @Test
    fun aCertificateErrorIsPassedOnlyForAStoredHomeAddressShowingThePinnedCertificate() {
        val der = byteArrayOf(9, 8, 7)
        val t = Routes.parse(reply(Routes.sha256(der)))!!
        assertTrue(Routes.mayProceed(t, "https", "192.168.1.32", 8768, der))
        assertTrue(Routes.mayProceed(t, "https", "laptop-r4uvue36.local", 8768, der))
        // Another certificate at the PC's address.
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.32", 8768, byteArrayOf(9, 8, 6)))
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.32", 8768, null))
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.32", 8768, ByteArray(0)))
        // The PC's certificate anywhere else: another port, another host, the website, the tailnet address.
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.32", 8200, der))
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.32", -1, der))
        assertFalse(Routes.mayProceed(t, "https", "192.168.1.33", 8768, der))
        assertFalse(Routes.mayProceed(t, "https", "example.com", -1, der))
        assertFalse(Routes.mayProceed(t, "https", "100.101.188.108", 8768, der))
        assertFalse(Routes.mayProceed(t, "wss", "192.168.1.32", 8768, der))
        // Nothing stored, or no home routes: every certificate error ends the request.
        assertFalse(Routes.mayProceed(null, "https", "192.168.1.32", 8768, der))
        assertFalse(Routes.mayProceed(Routes.parse(reply(null)), "https", "192.168.1.32", 8768, der))
        assertNotNull(t.pin)
    }
}
