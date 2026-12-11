package com.cyberdeck.dispatch

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.cert.CertificateException
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLPeerUnverifiedException

/**
 * Native calls to the PC (pairing check, voice shortcut, recordings, approval watcher, admin requests). Every request
 * carries the device token as "Authorization: Bearer"; POSTs also carry "X-CBM: 1", which the server requires.
 * Blocking: call off the main thread.
 *
 * Where a request goes is the [Pairing] it is given: the paired address itself, or one of the PC's other routes
 * (see [Routes] and [Link]). Two rules are kept here, whatever the caller meant:
 * - The token is never sent over plain http to anything but a tailnet address.
 * - A target with a pin (the PC on the home network) is connected to only if the server's certificate is the pinned
 *   one ([PinnedTls]). The check is set on that one connection; nothing process-wide is changed.
 */
object Api {
    private const val MAX_BODY = 4 * 1024 * 1024

    /**
     * Unit tests talk to a stand-in on this machine (127.0.0.1) over plain http. Nothing in the app sets this, and
     * all it can ever open is that one address.
     */
    @Volatile internal var allowLoopback = false

    /** Why there was no reply at all (code 0). */
    enum class Fault {
        NONE,
        /** Nothing answered, or the connection broke. */
        NO_ANSWER,
        /** Something answered but could not prove it is the PC: the wrong certificate. Nothing was sent to it. */
        NOT_TRUSTED,
        /** This app would not send the token there: plain http outside the tailnet. Nothing was sent. */
        BLOCKED,
    }

    /**
     * code is the HTTP status, or 0 when the PC could not be reached at all (fault then says why). date is the time
     * on the PC's clock when it answered (its Date header, in milliseconds), or 0 when it sent none: an admin request
     * expires by that clock.
     */
    class Reply(val code: Int, val body: String, val date: Long = 0, val fault: Fault = Fault.NONE) {
        fun json(): JSONObject? = try {
            JSONObject(body)
        } catch (e: Exception) {
            null
        }
    }

    /**
     * Lets another thread give up on a request that is in flight (the user cancelled while a recording was being
     * sent). cancel() closes the connection, which is network work: call it off the main thread too.
     */
    class Call {
        @Volatile private var connection: HttpURLConnection? = null

        @Volatile var cancelled = false
            private set

        internal fun attach(c: HttpURLConnection) {
            connection = c
            if (cancelled) c.disconnect()
        }

        fun cancel() {
            cancelled = true
            connection?.disconnect()
        }
    }

    /**
     * readMs is for a call the PC holds open on purpose (GET /api/elevate/request with wait): the wait for its answer
     * is then longer than the wait to reach it. call lets the screen that asked give up on it.
     */
    fun get(p: Pairing, path: String, timeoutMs: Int = 8000, readMs: Int = timeoutMs, call: Call? = null): Reply =
        send(p, path, null, "", timeoutMs, readMs, call)

    fun post(p: Pairing, path: String, body: JSONObject, timeoutMs: Int = 20000): Reply =
        send(p, path, body.toString().toByteArray(Charsets.UTF_8), "application/json", timeoutMs, timeoutMs, null)

    /**
     * POST a body that is not JSON: a recording for /api/talk/hear. The PC may take a while to work out what was
     * said, so the wait for its answer is much longer than the wait to reach it.
     */
    fun postBytes(
        p: Pairing, path: String, body: ByteArray, contentType: String,
        connectMs: Int = 7000, readMs: Int = 90000, call: Call? = null,
    ): Reply = send(p, path, body, contentType, connectMs, readMs, call)

    private fun send(
        p: Pairing, path: String, body: ByteArray?, contentType: String, connectMs: Int, readMs: Int, call: Call?,
    ): Reply {
        var c: HttpURLConnection? = null
        return try {
            val url = URL(p.baseUrl + path)
            // Asked of the address that will really be connected to, before anything is opened.
            val loopback = allowLoopback && url.protocol == "http" && url.host == "127.0.0.1"
            if (!loopback && !Routes.mayCarryToken(url.protocol, url.host)) return Reply(0, "", fault = Fault.BLOCKED)
            c = url.openConnection() as HttpURLConnection
            if (p.pin != null) {
                // A pin belongs to an https address. Anything else carrying one is a mistake, and is not asked.
                val tls = c as? HttpsURLConnection ?: return Reply(0, "", fault = Fault.BLOCKED)
                PinnedTls.apply(tls, p.pin)
            }
            call?.attach(c)
            if (call?.cancelled == true) return Reply(0, "", fault = Fault.NO_ANSWER)
            c.connectTimeout = connectMs
            c.readTimeout = readMs
            c.useCaches = false
            // A redirect would mean this is not the manager; never follow one with the token attached.
            c.instanceFollowRedirects = false
            c.setRequestProperty("Authorization", "Bearer " + p.token)
            c.setRequestProperty("Accept", "application/json")
            if (body != null) {
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", contentType)
                c.setRequestProperty("X-CBM", "1")
                c.setFixedLengthStreamingMode(body.size)
                c.outputStream.use { it.write(body) }
            }
            val code = c.responseCode
            val stream = if (code >= 400) c.errorStream else c.inputStream
            Reply(code, stream?.use { read(it) } ?: "", c.date)
        } catch (e: Exception) {
            Reply(0, "", fault = if (untrusted(e)) Fault.NOT_TRUSTED else Fault.NO_ANSWER)
        } finally {
            c?.disconnect()
        }
    }

    /**
     * GET a file from the PC into [to] (the app update). The same two rules as [send]: the token goes nowhere over
     * plain http but a tailnet address, and a pinned target must show the pinned certificate. Nothing is kept in
     * memory; a body longer than [limit] is cut off and answered as code 0. [progress] hears the bytes so far.
     * -> the status, with an empty body; on anything but 200 the file is not left behind.
     */
    fun download(
        p: Pairing, path: String, to: File, limit: Long,
        connectMs: Int = 8000, readMs: Int = 30000, call: Call? = null, progress: ((Long) -> Unit)? = null,
    ): Reply {
        var c: HttpURLConnection? = null
        var kept = false
        return try {
            val url = URL(p.baseUrl + path)
            val loopback = allowLoopback && url.protocol == "http" && url.host == "127.0.0.1"
            if (!loopback && !Routes.mayCarryToken(url.protocol, url.host)) return Reply(0, "", fault = Fault.BLOCKED)
            c = url.openConnection() as HttpURLConnection
            if (p.pin != null) {
                val tls = c as? HttpsURLConnection ?: return Reply(0, "", fault = Fault.BLOCKED)
                PinnedTls.apply(tls, p.pin)
            }
            call?.attach(c)
            if (call?.cancelled == true) return Reply(0, "", fault = Fault.NO_ANSWER)
            c.connectTimeout = connectMs
            c.readTimeout = readMs
            c.useCaches = false
            c.instanceFollowRedirects = false
            c.setRequestProperty("Authorization", "Bearer " + p.token)
            c.setRequestProperty("Accept", "application/vnd.android.package-archive")
            val code = c.responseCode
            if (code != 200) return Reply(code, "", c.date)
            to.parentFile?.mkdirs()
            var total = 0L
            c.inputStream.use { input ->
                to.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        total += n
                        if (total > limit) return Reply(0, "", fault = Fault.NO_ANSWER)
                        out.write(buf, 0, n)
                        progress?.invoke(total)
                    }
                }
            }
            kept = true
            Reply(200, "", c.date)
        } catch (e: Exception) {
            Reply(0, "", fault = if (untrusted(e)) Fault.NOT_TRUSTED else Fault.NO_ANSWER)
        } finally {
            c?.disconnect()
            if (!kept) to.delete()
        }
    }

    /** Whether a connection failed because the server's certificate was refused (the pin, or the system's check). */
    private fun untrusted(e: Throwable): Boolean {
        var cause: Throwable? = e
        var depth = 0
        while (cause != null && depth++ < 8) {
            if (cause is CertificateException || cause is SSLPeerUnverifiedException) return true
            cause = cause.cause
        }
        return false
    }

    private fun read(stream: InputStream): String {
        val out = ByteArrayOutputStream()
        val buf = ByteArray(16 * 1024)
        while (out.size() < MAX_BODY) {
            val n = stream.read(buf)
            if (n < 0) break
            out.write(buf, 0, n)
        }
        return out.toString("UTF-8")
    }
}
