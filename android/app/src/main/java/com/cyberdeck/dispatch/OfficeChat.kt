package com.cyberdeck.dispatch

import org.json.JSONObject

/**
 * What the app itself reads of the agents' chat: the answer to a line the owner just sent from this phone, and the
 * lines an agent addressed to the owner. Everything here comes from the PC's replies and is text to show, never
 * anything to act on.
 */
object OfficeChat {
    private val ID = Regex("""[A-Za-z0-9_.\-]{1,80}""")
    private val WHO = Regex("""[A-Za-z0-9][A-Za-z0-9 '._\-]{0,23}""")
    private const val MAX_TEXT = 600

    /** One line of the chat: who said it, when (the PC's clock, seconds) and what. */
    class Line(val id: String, val at: Double, val from: String, val text: String) {
        /** "Nova: the line", as it is shown and read aloud. */
        fun spoken(): String = if (from.isEmpty()) text else "$from: $text"
    }

    /**
     * The agents' answer to the line this phone sent, in what GET /api/office returned; null while there is none.
     * The chat is the top-level list "comms", newest first. The PC marks an answer with "reply_to", the id of the
     * owner's line. A PC that does not mark answers is asked for the newest line an agent addressed to the owner
     * after the owner's line.
     */
    fun reply(office: JSONObject?, sentId: String, sentAt: Double): Line? {
        val comms = office?.optJSONArray("comms") ?: return null
        var newest: Line? = null
        for (i in 0 until comms.length()) {
            val m = comms.optJSONObject(i) ?: continue
            val line = agentLine(m) ?: continue
            if (sentId.isNotEmpty() && text(m, "reply_to") == sentId) return line
            if (sentAt > 0 && line.at > sentAt && text(m, "to").equals("Owner", ignoreCase = true) &&
                (newest == null || line.at > newest.at)
            ) newest = line
        }
        return newest
    }

    /**
     * The lines agents addressed to the owner, oldest first, from /api/state ("office" → "to_owner"); null when the
     * PC is older and does not list them.
     */
    fun toOwner(state: JSONObject?): List<Line>? {
        val rows = state?.optJSONObject("office")?.optJSONArray("to_owner") ?: return null
        val out = ArrayList<Line>()
        for (i in 0 until rows.length()) {
            val m = rows.optJSONObject(i) ?: continue
            line(m)?.let { out.add(it) }
        }
        out.sortBy { it.at }
        return out
    }

    /**
     * The lines newer than the last one seen, with the newest time now seen. seenAt == null is the first look: it
     * only records what is there, so that turning the watcher on never announces old lines.
     */
    fun fresh(lines: List<Line>, seenAt: Double?): Pair<List<Line>, Double> {
        val newest = lines.maxOfOrNull { it.at } ?: (seenAt ?: 0.0)
        if (seenAt == null) return emptyList<Line>() to newest
        return lines.filter { it.at > seenAt } to maxOf(newest, seenAt)
    }

    /** A line an agent said: not the owner's own, and not an automatic notice. */
    private fun agentLine(m: JSONObject): Line? {
        if (text(m, "executor") == "owner" || text(m, "kind") == "owner" || m.optBoolean("notice", false)) return null
        return line(m)
    }

    private fun line(m: JSONObject): Line? {
        val body = text(m, "text")
        val at = m.optDouble("at", 0.0)
        if (body.isEmpty() || at.isNaN() || at <= 0) return null
        val id = text(m, "id").takeIf { ID.matches(it) } ?: "at-${at.toLong()}"
        val from = text(m, "from").takeIf { WHO.matches(it) } ?: ""
        return Line(id, at, from, body.take(MAX_TEXT))
    }

    /** JSON null arrives from optString as the word "null"; treat it as absent. */
    private fun text(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key).trim()
}
