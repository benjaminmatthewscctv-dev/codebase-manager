package com.cyberdeck.dispatch

import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.security.MessageDigest

/**
 * The ways to reach the PC, as it lists them in GET /api/remote/routes: over Tailscale, over the home network, and
 * through a website. Everything here is plain reading, checking and ordering; nothing touches the network.
 *
 * The rules that matter:
 * - tailscale: plain http is acceptable only to a tailnet address, where WireGuard already encrypts the link.
 * - lan: https to an address on a private network, and the only proof that the other end is the PC is its
 *   certificate's SHA-256 (the pin). No certificate authority, no host name.
 * - web: ordinary https, checked the way any browser checks it.
 * - A list (and its pin) is taken only from a reply that arrived over a route that was itself checked: see [mayStore].
 * Whatever does not pass is dropped while reading, so nothing later has to wonder whether a [Route] is allowed.
 */
object Routes {
    const val PATH = "/api/remote/routes"

    private const val MAX_URLS = 8          // of one kind; the PC sends up to five
    private const val MAX_URL_LENGTH = 200
    private val PIN = Regex("""[0-9a-f]{64}""")
    private val PC_NAME = Regex("""[A-Za-z0-9][A-Za-z0-9._\-]{0,62}""")
    private val WEB_PATH = Regex("""(/[A-Za-z0-9._~\-]+)*""")
    private val UNIQUE_LOCAL = Regex("""f[cd][0-9a-f]{2}:.*""")

    /** In the order they are tried. */
    enum class Kind(val wire: String) { LAN("lan"), TAILSCALE("tailscale"), WEB("web") }

    /**
     * One address of the PC that has passed the checks for its kind. url is where the pages and the API start, with
     * no slash at the end: "https://192.168.1.32:8768", or "https://example.com/dispatch" for a website that serves
     * them under a folder (path is then "/dispatch", otherwise empty).
     */
    class Route internal constructor(val kind: Kind, val scheme: String, val host: String, val port: Int, val path: String) {
        /** "192.168.1.32:8768", for showing. */
        val address: String = host + if (port == defaultPort(scheme)) "" else ":$port"
        val url: String = "$scheme://$address$path"

        /** Whether an address (as its scheme, host and port; port -1 is the scheme's own) is this route's origin. */
        fun at(scheme: String?, host: String?, port: Int): Boolean =
            scheme != null && scheme.equals(this.scheme, ignoreCase = true) && onHost(host) &&
                (if (port == -1) defaultPort(this.scheme) else port) == this.port

        fun onHost(host: String?): Boolean = host != null && bare(host).equals(bare(this.host), ignoreCase = true)

        /** Whether a page path is inside this route (a website may serve other things beside the PC's pages). */
        fun holds(path: String?): Boolean = this.path.isEmpty() || path == this.path || path.orEmpty().startsWith(this.path + "/")

        /** Whether a page path is the single-page app itself, not, say, a media file. */
        fun isApp(path: String?): Boolean {
            if (!holds(path)) return false
            val rest = path.orEmpty().removePrefix(this.path)
            return rest.isEmpty() || rest == "/" || rest == "/index.html"
        }

        override fun equals(other: Any?): Boolean = other is Route && other.kind == kind && other.url == url

        override fun hashCode(): Int = url.hashCode() * 31 + kind.hashCode()

        override fun toString(): String = "${kind.wire} $url"
    }

    /** What the PC said: its name, its routes, and the pin every lan route is held to (null without lan routes). */
    class Table(val host: String, val routes: List<Route>, val pin: String?)

    /** How a try at one route ended. code is the HTTP status when the PC (or something) gave an unexpected one. */
    enum class Verdict { WORKS, NO_ANSWER, NOT_TRUSTED, REFUSED, WRONG_REPLY, SKIPPED }

    class Tried(val route: Route, val verdict: Verdict, val code: Int = 0)

    // ------------------------------------------------------------------ reading

    /**
     * Read the PC's reply (or what was stored of it). Null when it is not a route list at all. Entries that break a
     * rule are left out one by one: an unknown kind, a url of the wrong scheme or to the wrong sort of address, lan
     * routes without a proper pin. Only the first entry of each kind counts, so there is never a second pin.
     */
    fun parse(json: JSONObject?): Table? {
        val list = json?.optJSONArray("routes") ?: return null
        val routes = ArrayList<Route>()
        var pin: String? = null
        val seen = HashSet<Kind>()
        for (i in 0 until minOf(list.length(), 12)) {
            val entry = list.optJSONObject(i) ?: continue
            val kind = Kind.entries.firstOrNull { it.wire == text(entry, "kind") } ?: continue
            if (!seen.add(kind)) continue
            val urls = entry.optJSONArray("urls") ?: continue
            val entryPin = if (kind == Kind.LAN) pin(text(entry, "cert_sha256")) ?: continue else null
            val found = ArrayList<Route>()
            for (u in 0 until minOf(urls.length(), MAX_URLS)) {
                val route = (urls.opt(u) as? String)?.let { route(kind, it) } ?: continue
                if (found.none { it.url == route.url }) found.add(route)
            }
            if (found.isEmpty()) continue
            if (kind == Kind.LAN) pin = entryPin
            routes.addAll(found)
        }
        return Table(text(json, "host").takeIf { PC_NAME.matches(it) }.orEmpty(), routes, pin)
    }

    /** The same shape the PC sends, so what is stored is read back through [parse] and checked again. */
    fun write(table: Table): String {
        val list = JSONArray()
        for (kind in Kind.entries) {
            val urls = table.routes.filter { it.kind == kind }.map { it.url }
            if (urls.isEmpty()) continue
            val entry = JSONObject().put("kind", kind.wire).put("urls", JSONArray(urls))
            if (kind == Kind.LAN) entry.put("cert_sha256", table.pin)
            list.put(entry)
        }
        return JSONObject().put("host", table.host).put("routes", list).toString()
    }

    fun same(a: Table?, b: Table?): Boolean = (a == null && b == null) || (a != null && b != null && write(a) == write(b))

    /** One url of a kind, or null when it is not allowed for that kind. */
    fun route(kind: Kind, raw: String): Route? {
        if (raw.length > MAX_URL_LENGTH) return null
        val uri = try {
            URI(raw)
        } catch (e: Exception) {
            return null
        }
        val scheme = uri.scheme?.lowercase() ?: return null
        val host = uri.host?.lowercase() ?: return null
        if (host.isEmpty() || uri.userInfo != null || uri.rawQuery != null || uri.rawFragment != null) return null
        if (uri.port != -1 && uri.port !in 1..65535) return null
        val path = (uri.rawPath ?: "").trimEnd('/')
        val allowed = when (kind) {
            // Plain http only inside the tailnet's tunnel. https to a tailnet name is ordinary https.
            Kind.TAILSCALE -> (scheme == "http" || scheme == "https") && PairLink.isTailnet(host) && path.isEmpty()
            // Never plain http, and only where no certificate authority could vouch for someone else: see isHome.
            Kind.LAN -> scheme == "https" && isHome(host) && path.isEmpty()
            Kind.WEB -> scheme == "https" && WEB_PATH.matches(path) && path.split('/').none { it == "." || it == ".." }
        }
        if (!allowed) return null
        return Route(kind, scheme, host, if (uri.port == -1) defaultPort(scheme) else uri.port, path)
    }

    /**
     * The address the phone was paired with, as a route. It is the one address trusted from the start (you pasted
     * its link), and the only one there is until the PC has listed others. PairLink accepts plain http for tailnet
     * addresses alone, so an https pairing to any other host is a website.
     */
    fun paired(baseUrl: String): Route? =
        route(Kind.TAILSCALE, baseUrl) ?: route(Kind.WEB, baseUrl)

    /**
     * An address on a home network: 10.x, 172.16-31.x, 192.168.x, an IPv6 unique-local address, or a .local name.
     * The PC lists nothing else as a lan route. It matters because the pin is the whole check for these: no public
     * certificate authority issues a certificate for such an address, so nothing but the PC's own certificate can
     * ever be accepted for one, in this app's own calls and in the WebView alike.
     */
    fun isHome(host: String): Boolean {
        val h = bare(host).lowercase()
        PairLink.quad(h)?.let { n -> return n[0] == 10 || (n[0] == 172 && n[1] in 16..31) || (n[0] == 192 && n[1] == 168) }
        if (':' in h) return UNIQUE_LOCAL.matches(h)
        return h.endsWith(".local") && h.length > ".local".length
    }

    // ------------------------------------------------------------------ the pin

    /** A pin written properly (64 hex digits) in lower case, or null. */
    fun pin(text: String?): String? = text?.trim()?.lowercase()?.takeIf { PIN.matches(it) }

    fun sha256(der: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(der).joinToString("") { "%02x".format(it) }

    /** Whether a certificate (DER) is the pinned one. Compared without stopping at the first difference. */
    fun pinMatches(pin: String?, der: ByteArray?): Boolean {
        val want = pin(pin) ?: return false
        if (der == null || der.isEmpty()) return false
        return MessageDigest.isEqual(want.toByteArray(Charsets.US_ASCII), sha256(der).toByteArray(Charsets.US_ASCII))
    }

    // ------------------------------------------------------------------ choosing and storing

    /**
     * The routes to try, best first: lan (only while the phone is on Wi-Fi or Ethernet, and only with a pin), then
     * Tailscale, then the website. The paired address is always among them. Within a kind, the route that worked
     * last time goes first.
     */
    fun candidates(table: Table?, paired: Route?, onLocalNet: Boolean, last: String?): List<Route> {
        val out = ArrayList<Route>()
        fun add(group: List<Route>) {
            for (r in group.sortedByDescending { it.url == last }) if (out.none { it.url == r.url }) out.add(r)
        }
        val listed = table?.routes.orEmpty()
        if (onLocalNet && table?.pin != null) add(listed.filter { it.kind == Kind.LAN })
        add(listed.filter { it.kind == Kind.TAILSCALE } + listOfNotNull(paired?.takeIf { it.kind == Kind.TAILSCALE }))
        add(listed.filter { it.kind == Kind.WEB } + listOfNotNull(paired?.takeIf { it.kind == Kind.WEB }))
        return out
    }

    /** Where to send a request for a route: its url, the phone's token, and for a lan route the pin it must show. */
    fun target(paired: Pairing, route: Route, table: Table?): Pairing =
        Pairing(route.url, paired.token, if (route.kind == Kind.LAN) table?.pin else null)

    /**
     * Whether a route list that arrived over `over` may replace the stored one (and with it the pin). Only a reply
     * from a checked connection may: a tailnet address, a lan connection that was held to the pin stored right now
     * (pinChecked is the pin that connection had to show), or https that the system's certificate authorities vouch
     * for. Never anything else: not a page, not a link, not a connection nobody checked.
     */
    fun mayStore(over: Route, pinChecked: String?, table: Table?): Boolean = when (over.kind) {
        Kind.LAN -> over.scheme == "https" && pin(pinChecked) != null && pin(pinChecked) == table?.pin
        Kind.TAILSCALE -> PairLink.isTailnet(over.host) && (over.scheme == "http" || over.scheme == "https")
        Kind.WEB -> over.scheme == "https"
    }

    /** Whether the device token may be sent to this scheme and host at all: https, or plain http to a tailnet address. */
    fun mayCarryToken(scheme: String?, host: String?): Boolean = when (scheme?.lowercase()) {
        "https" -> !host.isNullOrEmpty()
        "http" -> host != null && PairLink.isTailnet(host)
        else -> false
    }

    // ------------------------------------------------------------------ the page

    /** The route among those checked in this run of the app whose origin this is, or null. */
    fun pageRoute(verified: Collection<Route>, scheme: String?, host: String?, port: Int): Route? =
        verified.firstOrNull { it.at(scheme, host, port) }

    /**
     * Whether an address is the PC on whatever port: one of its checked routes, or another server on the same
     * machine such as Studio's media. https counts for the host of any checked route; plain http only for the host
     * of a checked route that is itself plain http, which is always a tailnet address.
     */
    fun onPc(verified: Collection<Route>, scheme: String?, host: String?): Boolean = when (scheme?.lowercase()) {
        "https" -> verified.any { it.onHost(host) }
        "http" -> verified.any { it.scheme == "http" && it.onHost(host) }
        else -> false
    }

    /**
     * Whether the WebView may go on past a certificate error: only for the exact origin of a stored lan route, and
     * only when the certificate that caused the error is the pinned one.
     */
    fun mayProceed(table: Table?, scheme: String?, host: String?, port: Int, der: ByteArray?): Boolean {
        val pin = table?.pin ?: return false
        return table.routes.any { it.kind == Kind.LAN && it.at(scheme, host, port) } && pinMatches(pin, der)
    }

    // ------------------------------------------------------------------ helpers

    private fun defaultPort(scheme: String): Int = if (scheme == "https") 443 else 80

    /** An IPv6 address is written with brackets in some places and without in others. */
    private fun bare(host: String): String = host.trim('[', ']')

    /** JSON null arrives from optString as the word "null"; treat it as absent. */
    private fun text(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key).trim()
}
