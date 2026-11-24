package com.cyberdeck.dispatch

import java.net.URI
import java.net.URLDecoder

/**
 * Reads a pairing link: http://100.x.y.z:8766/pair?t=<token>, as the PC's Dispatcher shows it.
 * The same link with the scheme codemap:// (codemap://100.x.y.z:8766/pair?t=<token>) opens this app directly.
 */
object PairLink {
    sealed class Result {
        class Ok(val pairing: Pairing) : Result()
        object NotALink : Result()
        object NotTailnet : Result()
    }

    private val LINK = Regex("""(?i)\b(?:https?|codemap)://[^\s<>"']+""")
    private val TOKEN = Regex("""[A-Za-z0-9_\-]{20,200}""")

    /** The first link in a piece of text (a shared message may wrap the link in other words). */
    fun firstLink(text: String?): String? = text?.let { LINK.find(it)?.value?.trimEnd('.', ',', ';', ')', ']') }

    fun parse(text: String): Result {
        val link = firstLink(text) ?: return Result.NotALink
        val uri = try {
            URI(link)
        } catch (e: Exception) {
            return Result.NotALink
        }
        val scheme = when (uri.scheme?.lowercase()) {
            "http", "codemap" -> "http"
            "https" -> "https"
            else -> return Result.NotALink
        }
        val host = uri.host ?: return Result.NotALink
        if (uri.userInfo != null || uri.path != "/pair") return Result.NotALink
        val token = queryValue(uri.rawQuery, "t") ?: return Result.NotALink
        if (!TOKEN.matches(token)) return Result.NotALink
        // Plain HTTP is safe only inside the tailnet's encrypted tunnel, so it is refused for any other address.
        if (scheme == "http" && !isTailnet(host)) return Result.NotTailnet
        val port = if (uri.port != -1) ":${uri.port}" else ""
        return Result.Ok(Pairing("$scheme://$host$port", token))
    }

    private fun queryValue(rawQuery: String?, name: String): String? {
        for (part in (rawQuery ?: return null).split('&')) {
            if (part.substringBefore('=') == name && part.contains('=')) {
                return try {
                    URLDecoder.decode(part.substringAfter('='), "UTF-8")
                } catch (e: Exception) {
                    null
                }
            }
        }
        return null
    }

    /**
     * Whether a URL (given as its scheme and host) points at the paired PC, on whatever port: the manager itself, or
     * another server on the same machine such as Studio's media on :8200. https always counts; plain http counts only
     * when the pairing itself is plain http, which parse() accepts for tailnet addresses alone.
     *
     * This is the rule for a PC with the one paired address. Since the PC can have several routes the app asks
     * [Routes.onPc] with all the verified ones; this is the same rule with just the paired address in the list.
     */
    fun samePc(baseUrl: String, scheme: String?, host: String?): Boolean =
        Routes.onPc(listOfNotNull(Routes.paired(baseUrl)), scheme, host)

    /** Tailscale addresses: 100.64.0.0/10, the tailnet's IPv6 prefix, and MagicDNS names under ts.net. */
    fun isTailnet(host: String): Boolean {
        val h = host.lowercase().trim('[', ']')
        if (h.endsWith(".ts.net")) return true
        if (h.startsWith("fd7a:115c:a1e0:")) return true
        val n = quad(h) ?: return false
        return n[0] == 100 && n[1] in 64..127
    }

    private val QUAD_PART = Regex("""0|[1-9][0-9]{0,2}""")

    /**
     * The four numbers of an IPv4 address written the plain way ("192.168.1.32"), or null for anything else. A part
     * with a sign or a leading zero is refused: some resolvers read "0100" as octal, so what was checked here and
     * what would be connected to could differ.
     */
    fun quad(host: String): List<Int>? {
        val parts = host.split('.')
        if (parts.size != 4 || !parts.all { QUAD_PART.matches(it) }) return null
        return parts.map { it.toInt() }.takeIf { n -> n.all { it <= 255 } }
    }
}
