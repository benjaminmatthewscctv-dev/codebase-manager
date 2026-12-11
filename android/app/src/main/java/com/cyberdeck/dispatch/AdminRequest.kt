package com.cyberdeck.dispatch

import org.json.JSONObject
import java.security.MessageDigest

/**
 * An administrator command the PC asks this phone to approve, as the phone understands it.
 *
 * The PC sends one text, `signed`. The phone signs that text byte for byte, and everything the consent screen shows
 * is read out of that same text, never from the other fields of the PC's reply. So a reply that says one thing in
 * its plain fields and another in the text to be signed cannot mislead you: the plain fields are not looked at.
 *
 * The program that carries the request (the manager) runs without administrator rights and is not trusted, so the
 * text is read strictly. [parse] accepts only the one way the PC writes it (keys sorted, no spaces, each key once,
 * plain values) and checks that by writing the fields out again and comparing with what arrived. A text that could
 * be read two ways, for example one that names the command twice, is not shown and not signed.
 */
object AdminRequest {
    /** The same limits the PC's elevation helper applies before it runs anything. */
    const val MAX_SIGNED = 16384
    const val MAX_COMMAND = 8000

    private val ID = Regex("a-[0-9a-f]{8}")

    /** What is shown to you, and [signed], the text all of it came from. */
    class Shown(
        val signed: String,
        val id: String,
        val command: String,
        val host: String,
        val cwd: String,
        val reason: String,
        val askedBy: String,
        val task: String?,
        val exp: Long,
    ) {
        /** "desktop" when this asks for control of the PC's desktop and not for a command to be run; else null. */
        val grant: String? = grantOf(command)
    }

    /** How the one line begins that the PC writes when an agent asks for the desktop. It is a comment, not a command. */
    const val DESKTOP_LINE = "# DESKTOP CONTROL, NOT A COMMAND: "

    /**
     * What a request grants when it is not a command to run: "desktop", or null for a command. Read from the text
     * that is signed, like everything else. Only a single line with nothing hidden in it counts, so a command cannot
     * borrow the gentler wording by starting with that line and carrying more on the next.
     */
    fun grantOf(command: String): String? =
        if (command.startsWith(DESKTOP_LINE) && command.none { it == '\n' || it == '\r' || it == '\t' } &&
            concealedCount(command) == 0
        ) "desktop" else null

    /** A request id as the PC makes them: "a-" and eight hex digits. Checked before an id goes anywhere. */
    fun isId(id: String?): Boolean = id != null && ID.matches(id)

    /**
     * The request inside a `signed` text, or null when it is not one this app will show: not the PC's exact form,
     * not version 1, or without a usable id, command, PC name or expiry.
     */
    fun parse(signed: String?): Shown? {
        if (signed == null || signed.length > MAX_SIGNED) return null
        // What is signed is the text as UTF-8. A text that does not survive that (half of a character pair) would be
        // signed as something other than what is shown.
        if (String(signed.toByteArray(Charsets.UTF_8), Charsets.UTF_8) != signed) return null
        val fields = read(signed) ?: return null
        if (canonical(fields) != signed) return null
        if (fields["v"] != 1L) return null
        val id = fields["id"] as? String ?: return null
        val command = fields["command"] as? String ?: return null
        val host = fields["host"] as? String ?: return null
        val exp = fields["exp"] as? Long ?: return null
        if (!isId(id) || host.isBlank() || exp <= 0) return null
        if (command.isBlank() || command.length > MAX_COMMAND || command.indexOf('\u0000') >= 0) return null
        val cwd = text(fields, "cwd") ?: return null
        val reason = text(fields, "reason") ?: return null
        val askedBy = text(fields, "asked_by") ?: return null
        val task = when (val t = fields["task"]) {
            null -> null
            is String -> t.ifEmpty { null }
            else -> return null
        }
        return Shown(signed, id, command, host, cwd, reason, askedBy, task, exp)
    }

    /** A field that may be left out but, when it is there, has to be text. */
    private fun text(fields: Map<String, Any?>, key: String): String? =
        if (!fields.containsKey(key)) "" else fields[key] as? String

    // ------------------------------------------------------------------ expiry

    /**
     * How far the PC's clock is ahead of this phone's, from the Date the PC put on a reply (0 when it sent none).
     * The expiry is a time on the PC's clock, so the countdown is worked out on that clock too.
     */
    fun clockOffsetMs(pcDateMs: Long, phoneNowMs: Long): Long = if (pcDateMs <= 0) 0 else pcDateMs - phoneNowMs

    /** Whole seconds until the request can no longer be approved; 0 once it has expired. */
    fun secondsLeft(exp: Long, nowMs: Long): Long {
        val ms = exp * 1000 - nowMs
        return if (ms <= 0) 0 else (ms + 999) / 1000
    }

    fun expired(exp: Long, nowMs: Long): Boolean = secondsLeft(exp, nowMs) == 0L

    /** 272 -> "4:32" */
    fun countdown(seconds: Long): String {
        val s = if (seconds < 0) 0 else seconds
        return (s / 60).toString() + ":" + (s % 60).toString().padStart(2, '0')
    }

    // ------------------------------------------------------------------ showing text from the PC

    /**
     * Text from the PC, made safe to read: characters that draw nothing or reorder what is drawn (controls, zero-width
     * marks, right-to-left overrides) are written out as <U+202E>, so a command cannot look like a different one.
     * Line ends and tabs stay as they are (a Windows line end shows as one line end).
     */
    fun reveal(text: String): String {
        val out = StringBuilder(text.length + 16)
        var i = 0
        while (i < text.length) {
            val cp = text.codePointAt(i)
            val n = Character.charCount(cp)
            when {
                cp == '\r'.code && i + 1 < text.length && text[i + 1] == '\n' -> Unit
                concealed(cp) -> out.append("<U+").append(cp.toString(16).uppercase().padStart(4, '0')).append('>')
                else -> out.appendCodePoint(cp)
            }
            i += n
        }
        return out.toString()
    }

    /** How many characters [reveal] writes out. More than none is worth a warning beside the command. */
    fun concealedCount(text: String): Int {
        var count = 0
        var i = 0
        while (i < text.length) {
            val cp = text.codePointAt(i)
            if (concealed(cp) && !(cp == '\r'.code && i + 1 < text.length && text[i + 1] == '\n')) count++
            i += Character.charCount(cp)
        }
        return count
    }

    private fun concealed(cp: Int): Boolean {
        if (cp == '\n'.code || cp == '\t'.code) return false
        return when (Character.getType(cp)) {
            Character.CONTROL.toInt(), Character.FORMAT.toInt(), Character.LINE_SEPARATOR.toInt(),
            Character.PARAGRAPH_SEPARATOR.toInt(), Character.PRIVATE_USE.toInt(), Character.SURROGATE.toInt(),
            Character.UNASSIGNED.toInt() -> true
            else -> false
        }
    }

    /** The end of a command's output, and whether its beginning was left out to keep it to [max] characters. */
    class Tail(val text: String, val total: Int, val cut: Boolean)

    fun tail(output: String, max: Int): Tail {
        if (output.length <= max) return Tail(output, output.length, false)
        var from = output.length - max
        if (Character.isLowSurrogate(output[from])) from++       // never start in the middle of a character pair
        return Tail(output.substring(from), output.length, true)
    }

    // ------------------------------------------------------------------ the key's number, and what the PC says of keys

    /**
     * The number that names a key, shown on the phone and typed at the PC: SHA-256 of the public key (its X.509
     * SubjectPublicKeyInfo bytes), the first 8 bytes as one unsigned number, its last 16 decimal digits, in four
     * groups as 1234-5678-9012-3456. Sixteen digits and not fewer, so that no other program can cheaply make a key
     * of its own with the same number and have it enrolled in this one's place.
     */
    fun code(spki: ByteArray): String {
        val hash = MessageDigest.getInstance("SHA-256").digest(spki)
        // The 8 bytes fill a Long to its sign bit, so the remainder has to be taken unsigned.
        var n = 0L
        for (i in 0 until 8) n = (n shl 8) or (hash[i].toLong() and 0xff)
        val digits = java.lang.Long.remainderUnsigned(n, CODE_MODULUS).toString().padStart(16, '0')
        return digits.chunked(4).joinToString("-")
    }

    private const val CODE_MODULUS = 10_000_000_000_000_000L     // 10^16

    /**
     * The number as the key screen shows it: two groups to a line, so that it can be large on a narrow phone.
     * Anything that is not a number of four groups is given back as it is.
     */
    fun codeLines(code: String): String {
        val groups = code.split('-')
        return if (groups.size == 4) groups[0] + "-" + groups[1] + "\n" + groups[2] + "-" + groups[3] else code
    }

    /** Whether /api/elevate/state lists a key with this number among the enrolled ones. */
    fun enrolled(elevate: JSONObject?, code: String): Boolean {
        val keys = elevate?.optJSONArray("keys") ?: return false
        for (i in 0 until keys.length()) {
            val k = keys.optJSONObject(i) ?: continue
            if (!k.isNull("code") && k.optString("code") == code) return true
        }
        return false
    }

    /** The number of the key the PC is holding for its enrol script, or null when it holds none. */
    fun pendingCode(elevate: JSONObject?): String? {
        val p = elevate?.optJSONObject("pending_key") ?: return null
        return if (p.isNull("code")) null else p.optString("code").ifEmpty { null }
    }

    /**
     * The ids of the admin requests /api/state says are waiting for a fingerprint. Null when the PC says nothing
     * about them at all (an older manager), which is not the same as "none are waiting".
     */
    fun waiting(state: JSONObject?): Set<String>? {
        val elevate = state?.optJSONObject("elevate") ?: return null
        val out = LinkedHashSet<String>()
        val ids = elevate.optJSONArray("waiting") ?: return out
        for (i in 0 until ids.length()) {
            val id = ids.optString(i)
            if (isId(id)) out.add(id)
        }
        return out
    }

    // ------------------------------------------------------------------ the PC's exact form

    /**
     * Read a text of the form {"key":value,...} whose values are text, whole numbers, true, false or null. Anything
     * else (spaces between the parts, a key given twice, a list, an object inside the object, a fraction) is not the
     * form the PC writes, and gives null.
     */
    internal fun read(s: String): Map<String, Any?>? {
        val n = s.length
        if (n < 2 || s[0] != '{' || s[n - 1] != '}') return null
        val out = LinkedHashMap<String, Any?>()
        if (n == 2) return out
        var i = 1
        while (true) {
            val key = StringBuilder()
            i = readString(s, i, key)
            if (i < 0 || i >= n || s[i] != ':') return null
            i++
            if (i >= n) return null
            val value: Any?
            when {
                s[i] == '"' -> {
                    val text = StringBuilder()
                    i = readString(s, i, text)
                    if (i < 0) return null
                    value = text.toString()
                }
                s.startsWith("null", i) -> {
                    value = null
                    i += 4
                }
                s.startsWith("true", i) -> {
                    value = true
                    i += 4
                }
                s.startsWith("false", i) -> {
                    value = false
                    i += 5
                }
                else -> {
                    val start = i
                    if (s[i] == '-') i++
                    while (i < n && s[i] in '0'..'9') i++
                    // 18 digits always fit in a Long; the PC's numbers (a time, a time limit, a version) are far smaller.
                    if (i - start > 18) return null
                    value = s.substring(start, i).toLongOrNull() ?: return null
                }
            }
            val name = key.toString()
            if (out.containsKey(name)) return null
            out[name] = value
            if (i >= n) return null
            if (s[i] == ',') {
                i++
                continue
            }
            return if (s[i] == '}' && i == n - 1) out else null
        }
    }

    /** Read the quoted text that starts at s[i] into out. -> the position after its closing quote, or -1. */
    private fun readString(s: String, start: Int, out: StringBuilder): Int {
        val n = s.length
        if (start >= n || s[start] != '"') return -1
        var i = start + 1
        while (i < n) {
            val c = s[i]
            when {
                c == '"' -> return i + 1
                c < ' ' -> return -1
                c != '\\' -> {
                    out.append(c)
                    i++
                }
                else -> {
                    if (i + 1 >= n) return -1
                    when (s[i + 1]) {
                        '"' -> out.append('"')
                        '\\' -> out.append('\\')
                        '/' -> out.append('/')
                        'b' -> out.append('\b')
                        'f' -> out.append('\u000C')
                        'n' -> out.append('\n')
                        'r' -> out.append('\r')
                        't' -> out.append('\t')
                        'u' -> {
                            if (i + 6 > n) return -1
                            val hex = s.substring(i + 2, i + 6)
                            if (!hex.all { it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' }) return -1
                            out.append(hex.toInt(16).toChar())
                            i += 4
                        }
                        else -> return -1
                    }
                    i += 2
                }
            }
        }
        return -1
    }

    /**
     * The fields written the one way the PC writes them: Python's json.dumps(sort_keys=True, separators=(",", ":"),
     * ensure_ascii=False). Keys in code point order; in text only the quote, the backslash and the characters below
     * the space are escaped.
     */
    internal fun canonical(fields: Map<String, Any?>): String {
        val out = StringBuilder()
        out.append('{')
        var first = true
        for (key in fields.keys.sortedWith(::byCodePoint)) {
            if (!first) out.append(',')
            first = false
            quote(out, key)
            out.append(':')
            when (val v = fields[key]) {
                null -> out.append("null")
                is String -> quote(out, v)
                else -> out.append(v.toString())        // a whole number, true or false
            }
        }
        return out.append('}').toString()
    }

    private fun quote(out: StringBuilder, text: String) {
        out.append('"')
        for (c in text) {
            when {
                c == '"' -> out.append("\\\"")
                c == '\\' -> out.append("\\\\")
                c == '\n' -> out.append("\\n")
                c == '\r' -> out.append("\\r")
                c == '\t' -> out.append("\\t")
                c == '\b' -> out.append("\\b")
                c == '\u000C' -> out.append("\\f")
                c < ' ' -> out.append("\\u").append(c.code.toString(16).padStart(4, '0'))
                else -> out.append(c)
            }
        }
        out.append('"')
    }

    /** Python orders text by code point; Kotlin's own order differs for characters outside the basic plane. */
    private fun byCodePoint(a: String, b: String): Int {
        var i = 0
        var j = 0
        while (i < a.length && j < b.length) {
            val x = a.codePointAt(i)
            val y = b.codePointAt(j)
            if (x != y) return x.compareTo(y)
            i += Character.charCount(x)
            j += Character.charCount(y)
        }
        return (a.length - i).compareTo(b.length - j)
    }
}
