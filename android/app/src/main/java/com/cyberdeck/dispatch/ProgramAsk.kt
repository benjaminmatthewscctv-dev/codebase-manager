package com.cyberdeck.dispatch

import org.json.JSONObject

/**
 * An agent's request to use a Windows program that the PC's dispatcher would not decide by itself. /api/state, which
 * every route may read, carries only the ids of the requests that wait. The phone says that one is waiting and opens
 * Agents, Desk, where the program, its arguments and the dispatcher's reasons are shown and where you answer.
 * Nothing is answered from a notification.
 */
object ProgramAsk {
    private val ID = Regex("p-[0-9a-f]{8}")

    /** A request id as the PC makes them: "p-" and eight hex digits. */
    fun isId(id: String?): Boolean = id != null && ID.matches(id)

    /**
     * The ids of the requests waiting now. Null when the PC says nothing about them at all (an older manager), which
     * is not the same as "none are waiting". Anything that is not an id is left out.
     */
    fun waiting(state: JSONObject?): Set<String>? {
        val crew = state?.optJSONObject("crew") ?: return null
        if (!crew.has("asks")) return null
        val out = LinkedHashSet<String>()
        val list = crew.optJSONArray("asks") ?: return out
        for (i in 0 until list.length()) {
            val id = list.opt(i) as? String ?: continue
            if (isId(id)) out.add(id)
        }
        return out
    }
}
