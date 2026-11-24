package com.cyberdeck.dispatch

import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit

/**
 * Finds a route to the PC that works right now. A route works if GET /api/remote/routes on it answers 200 within a
 * short time; that same answer is the PC's current route list.
 *
 * The order is fixed: the home network first, then Tailscale, then the website. The home-network addresses are asked
 * all at once, because all but one of them are usually dead (the PC lists every address it has), and waiting for
 * each in turn would take seconds. The Tailscale route is asked at the same moment, so when home does not answer its
 * reply is already there; it is used only once every home address has failed or run out of time. The website is
 * asked last, and only when nothing else worked.
 *
 * This class asks and decides; it stores nothing. [Link] holds the result.
 */
class RouteChoice(
    private val pool: Executor,
    private val probe: (Pairing, Int, Api.Call) -> Api.Reply = { to, ms, call -> Api.get(to, Routes.PATH, ms, ms, call) },
) {
    /**
     * route is the one to use, or null when none works; refused then says the PC itself turned the token down.
     * table is the route list to hold from now on (it may be the one passed in). single is true when the PC has no
     * route list at all (an older manager: it answered 404), so there is only the paired address, as before.
     */
    class Result(
        val route: Routes.Route?,
        val refused: Boolean,
        val single: Boolean,
        val table: Routes.Table?,
        val tried: List<Routes.Tried>,
        val interrupted: Boolean = false,
    )

    fun choose(paired: Pairing, table: Routes.Table?, onLocalNet: Boolean, last: String?): Result {
        val home = Routes.paired(paired.baseUrl)
        val all = Routes.candidates(table, home, onLocalNet, last)
        val tried = LinkedHashMap<String, Routes.Tried>()
        if (!onLocalNet && table?.pin != null) {
            for (r in table.routes) if (r.kind == Routes.Kind.LAN) tried[r.url] = Routes.Tried(r, Routes.Verdict.SKIPPED)
        }
        val later = all.filter { it.kind == Routes.Kind.WEB && it.url != home?.url }
        val first = all.filter { it !in later }
        val won = try {
            race(paired, table, first, home, all.size == 1, last, tried) ?: race(paired, table, later, home, false, last, tried)
        } catch (e: InterruptedException) {
            Thread.currentThread().interrupt()      // the screen that asked is closing
            return Result(null, false, false, table, tried.values.toList(), interrupted = true)
        }
        if (won == null) {
            // A website in front of the PC may have rules of its own, so only the PC's own word counts as a refusal.
            val refused = tried.values.any {
                it.verdict == Routes.Verdict.REFUSED && (it.route.kind != Routes.Kind.WEB || it.route.url == home?.url)
            }
            return Result(null, refused, false, table, tried.values.toList())
        }
        val (route, reply) = won
        val pinChecked = if (route.kind == Routes.Kind.LAN) table?.pin else null
        val allowed = Routes.mayStore(route, pinChecked, table)
        if (reply.code == 404) {
            // An older PC: it has no routes to list, so none are kept.
            return Result(route, false, true, if (allowed) null else table, tried.values.toList())
        }
        val listed = Routes.parse(reply.json())
        return Result(route, false, false, if (allowed && listed != null) listed else table, tried.values.toList())
    }

    /**
     * Ask every route of the group at once and take the best that works: kinds in their order, and within a kind
     * the first in the list that has answered. The route that worked last time is first in its kind, and when
     * another of its kind answers before it, it is given a moment more: without that, two addresses that both work
     * would take turns winning, and every turn would load the page again. Null when none works. What became of each
     * is written into tried.
     */
    private fun race(
        paired: Pairing, table: Routes.Table?, group: List<Routes.Route>, home: Routes.Route?, alone: Boolean,
        last: String?, tried: MutableMap<String, Routes.Tried>,
    ): Pair<Routes.Route, Api.Reply>? {
        if (group.isEmpty()) return null
        val done = LinkedBlockingQueue<Pair<Routes.Route, Api.Reply>>()
        val calls = HashMap<Routes.Route, Api.Call>()
        val began = System.nanoTime()
        for (r in group) {
            val call = Api.Call()
            calls[r] = call
            val to = Routes.target(paired, r, table)
            val ms = limit(r, alone)
            try {
                pool.execute {
                    val reply = try {
                        probe(to, ms, call)
                    } catch (e: Exception) {
                        Api.Reply(0, "", fault = Api.Fault.NO_ANSWER)
                    }
                    done.put(r to reply)
                }
            } catch (e: RejectedExecutionException) {
                done.put(r to Api.Reply(0, "", fault = Api.Fault.NO_ANSWER))
            }
        }
        val got = HashMap<Routes.Route, Api.Reply>()
        val waitedFor = HashSet<Routes.Route>()
        var winner: Routes.Route? = null
        try {
            for (kind in Routes.Kind.entries) {
                val set = group.filter { it.kind == kind }
                if (set.isEmpty()) continue
                waitedFor.addAll(set)
                val deadline = set.maxOf { limit(it, alone) } + GRACE_MS
                val favourite = set.firstOrNull { it.url == last }
                while (true) {
                    winner = set.firstOrNull { works(it, got[it], home) }
                    val spent = (System.nanoTime() - began) / 1_000_000
                    val holdOn = winner != null && favourite != null && favourite !in got && spent < PREFER_MS
                    if ((winner != null && !holdOn) || set.all { it in got }) break
                    val left = (if (holdOn) PREFER_MS else deadline) - spent
                    // Out of time: with a winner in hand it is taken, without one this kind has failed.
                    val next = (if (left > 0) done.poll(left, TimeUnit.MILLISECONDS) else null) ?: break
                    got[next.first] = next.second
                }
                if (winner != null) break
            }
        } finally {
            // Whoever has not answered by now is not waited for: their connections are closed.
            for ((r, call) in calls) if (r !in got) call.cancel()
        }
        for (r in group) {
            if (r !in waitedFor) continue       // a better kind won before this one's turn came
            val reply = got[r]
            tried[r.url] = when {
                reply == null -> Routes.Tried(r, Routes.Verdict.NO_ANSWER)
                works(r, reply, home) -> Routes.Tried(r, Routes.Verdict.WORKS)
                reply.code == 401 || reply.code == 403 -> Routes.Tried(r, Routes.Verdict.REFUSED, reply.code)
                reply.code == 0 && reply.fault == Api.Fault.NOT_TRUSTED -> Routes.Tried(r, Routes.Verdict.NOT_TRUSTED)
                reply.code == 0 -> Routes.Tried(r, Routes.Verdict.NO_ANSWER)
                else -> Routes.Tried(r, Routes.Verdict.WRONG_REPLY, reply.code)
            }
        }
        return winner?.let { it to got.getValue(it) }
    }

    /**
     * 200 is the PC with a route list. 404 counts only at the paired address: there it is an older PC that has no
     * such list, and the app goes on as it always did. Anywhere else a 404 is just something that is not the manager.
     */
    private fun works(route: Routes.Route, reply: Api.Reply?, home: Routes.Route?): Boolean =
        reply != null && (reply.code == 200 || (reply.code == 404 && route.url == home?.url))

    /**
     * How long a route gets to answer. With a single candidate there is nothing to fall back to and nothing to be
     * quick for, so it gets the seven seconds the app always gave the paired address.
     */
    private fun limit(route: Routes.Route, alone: Boolean): Int = when {
        alone -> ALONE_MS
        route.kind == Routes.Kind.LAN -> LAN_MS
        else -> OTHER_MS
    }

    companion object {
        const val LAN_MS = 1500
        const val OTHER_MS = 4000
        const val ALONE_MS = 7000
        private const val GRACE_MS = 250L       // for a reply that was already on its way when the time ran out
        private const val PREFER_MS = 400L      // how long the route that worked last is waited for once another has answered
    }
}
