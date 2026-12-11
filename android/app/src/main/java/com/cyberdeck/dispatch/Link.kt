package com.cyberdeck.dispatch

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/**
 * The route to the PC that is in use, for the whole app: the page, the watcher, the fingerprint screens and speech
 * all send through it, so they switch together.
 *
 * A route is chosen ([choose], which asks the PC over each candidate: see [RouteChoice]) when the app starts, when
 * it comes to the front, when the phone's network changes, and when the route in use has failed twice running.
 * What the PC lists is kept in [PairStore] beside the pairing, and replaced only by a list that arrived over a route
 * that was itself checked ([Routes.mayStore]). Nothing a page says and no link can change it.
 *
 * "Verified" below means: chosen in this run of the app, after the PC answered over it with this phone's token, the
 * home network's certificate having matched the pin. Those are the only addresses the app treats as the PC's.
 */
object Link {
    /** Told, on the main thread, when the route in use changes. Null: no route works at the moment. */
    interface Listener {
        fun onRoute(route: Routes.Route?)
    }

    sealed class Outcome {
        class Ok(val route: Routes.Route) : Outcome()

        /** The PC was reached and did not accept this phone's token. */
        object Refused : Outcome()

        object Offline : Outcome()
    }

    private const val SETTLE_MS = 800L      // a change of network arrives as several events; they are answered once

    private val pool = Executors.newCachedThreadPool { r -> Thread(r, "dispatch-route").apply { isDaemon = true } }
    private val timer = Executors.newSingleThreadScheduledExecutor { r -> Thread(r, "dispatch-net").apply { isDaemon = true } }
    private val main = Handler(Looper.getMainLooper())
    private val listeners = CopyOnWriteArraySet<Listener>()

    private val choosing = Any()            // one choice at a time; whoever waits takes its result
    private val lock = Any()                // guards everything below, and is never held while the network is asked
    private var loaded = false
    private var epoch = 0                   // goes up when the PC is forgotten or paired anew
    private var table: Routes.Table? = null
    private var last: String? = null
    private var current: Routes.Route? = null
    private var single = false              // the PC has no route list (an older manager): one address, as before
    private val verified = HashSet<Routes.Route>()
    private var tried: List<Routes.Tried> = emptyList()
    private var fails = 0
    private var changes = 0                 // counts changes of network
    private var chosenFor = -1              // the count the current choice was made at; a different one means stale
    private var chosenAt = 0L
    private var outcome: Outcome = Outcome.Offline
    private var settling: ScheduledFuture<*>? = null
    private val localNets = HashSet<Network>()
    private var watching = false

    // ------------------------------------------------------------------ what is in use

    fun route(): Routes.Route? = synchronized(lock) { current }

    /**
     * The route to name on screen, or null when there is nothing to say: no route yet, or a PC with a single address
     * (the app then looks as it did before there were routes).
     */
    fun shown(): Routes.Route? = synchronized(lock) { if (single) null else current }

    /** True when there has only ever been the paired address to try. */
    fun onlyPaired(ctx: Context): Boolean = synchronized(lock) {
        load(ctx.applicationContext)
        table == null
    }

    /** The pin the PC's home-network certificate is held to, or null when the PC has listed no home route. */
    fun pin(): String? = synchronized(lock) { table?.pin }

    /** What the last choice tried and how each ended, for the offline screen. */
    fun tried(): List<Routes.Tried> = synchronized(lock) { tried }

    /** The kinds of route a choice made now would try, for the connecting screen. */
    fun kinds(ctx: Context, paired: Pairing): List<Routes.Kind> {
        val app = ctx.applicationContext
        val local = onLocalNet(app)
        return synchronized(lock) {
            load(app)
            Routes.candidates(table, Routes.paired(paired.baseUrl), local, last).map { it.kind }.distinct()
        }
    }

    fun label(ctx: Context, kind: Routes.Kind): String = ctx.getString(
        when (kind) {
            Routes.Kind.LAN -> R.string.route_lan
            Routes.Kind.TAILSCALE -> R.string.route_tailscale
            Routes.Kind.WEB -> R.string.route_web
        }
    )

    /** The route whose page this address is, if it is one verified in this run of the app. */
    fun pageRoute(scheme: String?, host: String?, port: Int): Routes.Route? =
        synchronized(lock) { Routes.pageRoute(verified, scheme, host, port) }

    /** The PC on any port: see [Routes.onPc]. */
    fun onPc(scheme: String?, host: String?): Boolean = synchronized(lock) { Routes.onPc(verified, scheme, host) }

    /** For the WebView's certificate errors: see [Routes.mayProceed]. */
    fun certificateOk(scheme: String?, host: String?, port: Int, der: ByteArray?): Boolean =
        synchronized(lock) { Routes.mayProceed(table, scheme, host, port, der) }

    fun attach(ctx: Context, listener: Listener) {
        synchronized(lock) { load(ctx.applicationContext) }
        listeners.add(listener)
    }

    fun detach(listener: Listener) {
        listeners.remove(listener)
    }

    /** The PC was forgotten or paired anew (PairStore has already dropped what it held): start from nothing. */
    fun forget() = synchronized(lock) {
        epoch++
        loaded = false
        table = null
        last = null
        current = null
        single = false
        verified.clear()
        tried = emptyList()
        fails = 0
        chosenFor = -1
        chosenAt = 0L
        outcome = Outcome.Offline
    }

    // ------------------------------------------------------------------ choosing

    /**
     * Find the route to use. Blocking (up to about eight seconds when nothing answers): call off the main thread.
     * fresh = false is for a caller that only needs some route: it gets the one in use unless there is none or the
     * network has changed since it was chosen.
     */
    fun choose(ctx: Context, paired: Pairing, fresh: Boolean = true): Outcome {
        val app = ctx.applicationContext
        val asked = SystemClock.elapsedRealtime()
        synchronized(choosing) {
            val before: Routes.Table?
            val lastGood: String?
            val mine: Int
            val seen: Int
            synchronized(lock) {
                load(app)
                // Another caller chose while this one waited its turn: that answer is as fresh as a new one.
                if (chosenAt >= asked) return outcome
                if (!fresh && current != null && chosenFor == changes) return outcome
                before = table
                lastGood = last
                mine = epoch
                seen = changes
            }
            val result = RouteChoice(pool).choose(paired, before, onLocalNet(app), lastGood)
            if (result.interrupted) return Outcome.Offline
            val now: Routes.Route?
            val changed: Boolean
            val answer: Outcome
            synchronized(lock) {
                if (mine != epoch) return Outcome.Offline      // forgotten or paired anew meanwhile: none of this applies
                if (!Routes.same(result.table, table)) {
                    // A new pin makes every lan address unproven again, and a route no longer listed is no longer the PC's.
                    if (result.table?.pin != table?.pin) verified.removeAll { it.kind == Routes.Kind.LAN }
                    table = result.table
                    PairStore.setRoutes(app, result.table?.let { Routes.write(it) })
                }
                val listed = table?.routes.orEmpty().map { it.url } + listOfNotNull(Routes.paired(paired.baseUrl)?.url)
                verified.removeAll { it.url !in listed }
                for (t in result.tried) if (t.verdict == Routes.Verdict.NOT_TRUSTED) verified.remove(t.route)
                now = result.route
                if (now != null) {
                    verified.add(now)
                    if (now.url != last) {
                        last = now.url
                        PairStore.setLastRoute(app, now.url)
                    }
                }
                changed = now != current
                current = now
                single = result.single
                tried = result.tried
                fails = 0
                chosenFor = seen
                chosenAt = SystemClock.elapsedRealtime()
                answer = when {
                    now != null -> Outcome.Ok(now)
                    result.refused -> Outcome.Refused
                    else -> Outcome.Offline
                }
                outcome = answer
            }
            if (changed) main.post { for (l in listeners) l.onRoute(now) }
            return answer
        }
    }

    // ------------------------------------------------------------------ sending

    /** [Api.get] over the route in use. Blocking. */
    fun get(
        ctx: Context, paired: Pairing, path: String, timeoutMs: Int = 8000, readMs: Int = timeoutMs, call: Api.Call? = null,
    ): Api.Reply = via(ctx, paired, call) { Api.get(it, path, timeoutMs, readMs, call) }

    /** [Api.post] over the route in use. A POST that got no reply is never sent again by itself: it may have arrived. */
    fun post(ctx: Context, paired: Pairing, path: String, body: JSONObject, timeoutMs: Int = 20000): Api.Reply =
        via(ctx, paired, null) { Api.post(it, path, body, timeoutMs) }

    /** [Api.postBytes] over the route in use. */
    fun postBytes(
        ctx: Context, paired: Pairing, path: String, body: ByteArray, contentType: String, call: Api.Call? = null,
    ): Api.Reply = via(ctx, paired, call) { Api.postBytes(it, path, body, contentType, call = call) }

    /** [Api.download] over the route in use. */
    fun download(
        ctx: Context, paired: Pairing, path: String, to: java.io.File, limit: Long,
        call: Api.Call? = null, progress: ((Long) -> Unit)? = null,
    ): Api.Reply = via(ctx, paired, call) { Api.download(it, path, to, limit, call = call, progress = progress) }

    private fun via(ctx: Context, paired: Pairing, call: Api.Call?, send: (Pairing) -> Api.Reply): Api.Reply {
        val app = ctx.applicationContext
        val need = synchronized(lock) { current == null || chosenFor != changes }
        val found = if (need) choose(app, paired, fresh = false) else null
        val to = synchronized(lock) { current?.let { Routes.target(paired, it, table) } }
        if (to == null) {
            // No route works. If that is because the PC answered and turned this phone's token down, the caller
            // hears the PC's own answer (401), as it would have from the paired address, and not "unreachable".
            return if (found === Outcome.Refused) Api.Reply(401, "") else Api.Reply(0, "", fault = Api.Fault.NO_ANSWER)
        }
        val reply = send(to)
        // A call the screen gave up on says nothing about the route.
        if (call?.cancelled != true) noted(app, paired, to, reply.code != 0)
        return reply
    }

    /** Two failures running on the route in use: look for a route again, without holding up whoever just failed. */
    private fun noted(app: Context, paired: Pairing, to: Pairing, ok: Boolean) {
        synchronized(lock) {
            if (current?.url != to.baseUrl) return      // the route has changed since; this says nothing about the new one
            if (ok) {
                fails = 0
                return
            }
            if (++fails < 2) return
            fails = 0
            chosenFor = -1
        }
        later { choose(app, paired, fresh = false) }
    }

    private fun later(work: () -> Unit) {
        try {
            pool.execute {
                try {
                    work()
                } catch (e: Exception) {
                    // A choice that could not be made is made again the next time something is sent.
                }
            }
        } catch (e: RejectedExecutionException) {
            // The process is going away.
        }
    }

    // ------------------------------------------------------------------ the phone's network

    /** Read what is stored and start hearing about the network. Called with the lock held. */
    private fun load(app: Context) {
        if (loaded) return
        loaded = true
        table = try {
            PairStore.routes(app)?.let { Routes.parse(JSONObject(it)) }
        } catch (e: Exception) {
            null
        }
        last = PairStore.lastRoute(app)
        if (!watching) {
            watching = true
            later { watchNetwork(app) }
        }
    }

    private fun watchNetwork(app: Context) {
        try {
            val cm = app.getSystemService(ConnectivityManager::class.java) ?: return
            // Wi-Fi and Ethernet themselves, not a VPN running over them: is the phone on a local network at all.
            val local = NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .addTransportType(NetworkCapabilities.TRANSPORT_ETHERNET)
                .build()
            cm.registerNetworkCallback(local, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    synchronized(lock) { localNets.add(network) }
                    networkChanged(app)
                }

                override fun onLost(network: Network) {
                    synchronized(lock) { localNets.remove(network) }
                    networkChanged(app)
                }
            })
            // And whatever carries the phone's traffic now: mobile data coming or going, a VPN going up or down.
            cm.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = networkChanged(app)

                override fun onLost(network: Network) = networkChanged(app)
            })
        } catch (e: RuntimeException) {
            // Android would not say. Routes are then chosen at start, on coming to the front and after failures only.
        }
    }

    private fun networkChanged(app: Context) {
        synchronized(lock) {
            changes++
            settling?.cancel(false)
            settling = try {
                timer.schedule({ later { rechoose(app) } }, SETTLE_MS, TimeUnit.MILLISECONDS)
            } catch (e: RejectedExecutionException) {
                null
            }
        }
    }

    /**
     * The network changed. With the page on screen or the watcher running the new route is found now; otherwise it
     * is found the next time something is sent (the choice in use is already marked as out of date).
     */
    private fun rechoose(app: Context) {
        if (listeners.isEmpty()) return
        val paired = PairStore.load(app) ?: return
        choose(app, paired, fresh = false)
    }

    /** Whether the phone is on Wi-Fi or Ethernet, the only time the home network's addresses are worth asking. */
    private fun onLocalNet(app: Context): Boolean {
        synchronized(lock) { if (localNets.isNotEmpty()) return true }
        return try {
            val cm = app.getSystemService(ConnectivityManager::class.java)
            val caps = cm?.getNetworkCapabilities(cm.activeNetwork) ?: return false
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
        } catch (e: RuntimeException) {
            true        // cannot tell: asking costs a second and a half, and the pin decides whatever answers
        }
    }
}
