package com.cyberdeck.dispatch

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the app itself needs to know about the Dispatcher's persona: its name, which tasks are this phone's own, and
 * what the persona said when one of them ended. Everything here is read from the PC's replies and treated as text
 * to show, never as anything to act on.
 */
object Persona {
    private val NAME = Regex("""[A-Za-z0-9][A-Za-z0-9 '._\-]{0,23}""")
    private val TASK_ID = Regex("""[A-Za-z0-9_.\-]{1,80}""")
    private val MARKUP = Regex("""[*#`_>|]+""")

    /** A task of this phone's that has ended. */
    class Ended(val id: String, val failed: Boolean)

    /** The persona's name from /api/state, or null when the PC is older or sent something that is not a name. */
    fun name(state: JSONObject?): String? {
        val p = state?.optJSONObject("persona") ?: return null
        if (p.isNull("name")) return null
        return p.optString("name").trim().takeIf { NAME.matches(it) }
    }

    /** "device:phone": how the PC signs the tasks this phone sends. Empty when the PC does not say. */
    fun me(state: JSONObject?): String {
        if (state == null || state.isNull("you")) return ""
        val you = state.optString("you")
        return if (you.startsWith("device:") && you.length > 7) you else ""
    }

    /**
     * This phone's tasks that have ended and were not known yet, in the order the PC lists them, with the full set of
     * ended ones now listed. known == null is the first look: it only records what is there, so that opening the
     * watcher never announces old answers.
     */
    fun ended(tasks: JSONArray?, me: String, known: Set<String>?): Pair<List<Ended>, Set<String>> {
        val fresh = ArrayList<Ended>()
        val now = LinkedHashSet<String>()
        if (tasks == null || me.isEmpty()) return fresh to now
        for (i in 0 until tasks.length()) {
            val t = tasks.optJSONObject(i) ?: continue
            val id = t.optString("id")
            val state = t.optString("state")
            if (!TASK_ID.matches(id) || t.optString("actor") != me || (state != "done" && state != "failed")) continue
            now.add(id)
            if (known != null && id !in known) fresh.add(Ended(id, state == "failed"))
        }
        return fresh to now
    }

    /**
     * What the persona said about a finished task: its spoken report, or its own reply, or failing both the start of
     * the written report with the markup taken out.
     */
    fun spoken(task: JSONObject, limit: Int = 600): String {
        val said = text(task, "spoken")
        if (said.isNotEmpty()) return said.take(limit)
        val result = text(task, "result")
        val direct = task.optJSONObject("plan")?.optString("kind") == "reply"
        val plain = if (direct) result else MARKUP.replace(result, "")
        return plain.split(Regex("""\s+""")).filter { it.isNotEmpty() }.joinToString(" ").take(limit)
    }

    /** Why a task failed, in the PC's words. */
    fun failure(task: JSONObject, limit: Int = 300): String =
        text(task, "error").ifEmpty { text(task, "status") }.take(limit)

    /** JSON null arrives from optString as the word "null"; treat it as absent. */
    private fun text(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key).trim()
}
