package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

/** Api against a stand-in that applies the manager's rules for a paired device (cbm/server.py, remote listener). */
class ApiTest {
    private lateinit var server: ServerSocket
    private lateinit var base: String
    @Volatile private var lastBody = ""
    @Volatile private var lastType = ""
    @Volatile private var lastBytes = ByteArray(0)
    @Volatile private var lastAuth = ""
    @Volatile private var lastPath = ""
    @Volatile private var connections = 0

    @Before
    fun start() {
        // The stand-in is plain http on this machine, which the app itself never sends the token to (see below).
        Api.allowLoopback = true
        server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        base = "http://127.0.0.1:${server.localPort}"
        thread(isDaemon = true) {
            try {
                while (true) server.accept().use {
                    connections++
                    answer(it)
                }
            } catch (e: Exception) {
                // the test closed the server
            }
        }
    }

    @After
    fun stop() {
        Api.allowLoopback = false
        server.close()
    }

    private fun answer(socket: Socket) {
        val input = socket.getInputStream()
        val head = StringBuilder()
        while (!head.endsWith("\r\n\r\n")) {
            val b = input.read()
            if (b < 0) return
            head.append(b.toChar())
        }
        val lines = head.trim().split("\r\n")
        val (method, path) = lines[0].split(' ')
        val headers = lines.drop(1).associate { it.substringBefore(':').trim().lowercase() to it.substringAfter(':').trim() }
        val body = ByteArray(headers["content-length"]?.toInt() ?: 0)
        var got = 0
        while (got < body.size) got += input.read(body, got, body.size - got)

        val post = method == "POST"
        var extra = ""
        val (code, text) = when {
            headers["authorization"] != "Bearer good-token" -> 401 to "Not paired."
            post && headers["x-cbm"] != "1" -> 401 to """{"error":"forbidden"}"""
            path == "/moved" -> {
                extra = "Location: /api/state\r\n"
                302 to ""
            }
            // The app update: a file of a known size and content (cbm/appupdate.py streams the published APK).
            !post && path == "/api/app/apk?code=9" -> 200 to "apk-".repeat(50_000)
            !post && path == "/api/app/apk?code=8" -> 409 to """{"error":"that build is no longer the one on offer","code":9}"""
            !post && path == "/api/state" -> 200 to """{"dispatch":{"tasks":[{"id":"t-1","state":"needs_approval"}],"pending":1}}"""
            post && path == "/api/dispatch" -> {
                lastBody = String(body, Charsets.UTF_8)
                lastType = headers["content-type"] ?: ""
                200 to """{"id":"t-9f2c1a","state":"planning"}"""
            }
            post && path == "/api/talk/hear" -> {
                lastBytes = body
                lastType = headers["content-type"] ?: ""
                lastAuth = headers["authorization"] ?: ""
                if (body.size <= 44) 400 to """{"error":"the recording is too short to hold speech"}"""
                else 200 to """{"text":"list the projects","clip":"u-1a2b3c4d","engine":"whisper-service (x)","seconds":0.5,"no_speech":0.02,"logprob":-0.31,"learned":true}"""
            }
            post && path == "/api/slow" -> {
                Thread.sleep(3000)
                200 to "{}"
            }
            // An admin request, held open as the manager holds it while its state is still the one the caller has seen.
            !post && path.startsWith("/api/elevate/request?") -> {
                lastPath = path
                extra = "Date: Sun, 15 Nov 2026 10:00:00 GMT\r\n"
                if (path.contains("wait=")) Thread.sleep(1500)
                200 to """{"id":"a-1f2e3d4c","state":"waiting"}"""
            }
            post && path == "/api/elevate/approve" -> {
                lastBody = String(body, Charsets.UTF_8)
                403 to """{"error":"that signature is not from a fingerprint key enrolled at this PC"}"""
            }
            else -> 404 to """{"error":"not found"}"""
        }
        val bytes = text.toByteArray()
        socket.getOutputStream().apply {
            write("HTTP/1.1 $code X\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n$extra\r\n".toByteArray())
            write(bytes)
            flush()
        }
    }

    @Test
    fun downloadsAFileToDiskAndSaysHowFarItIs() {
        val to = java.io.File.createTempFile("dispatch", ".apk")
        to.delete()
        var seen = 0L
        var calls = 0
        try {
            val r = Api.download(Pairing(base, "good-token"), "/api/app/apk?code=9", to, 200_000) { seen = it; calls++ }
            assertEquals(200, r.code)
            assertEquals(200_000L, to.length())
            assertEquals("apk-".repeat(50_000), to.readText())
            assertEquals(200_000L, seen)
            assertTrue(calls >= 1)
        } finally {
            to.delete()
        }
    }

    @Test
    fun aDownloadThatIsRefusedOrTooLongLeavesNoFile() {
        val to = java.io.File.createTempFile("dispatch", ".apk")
        try {
            assertEquals(409, Api.download(Pairing(base, "good-token"), "/api/app/apk?code=8", to, 200_000).code)
            assertTrue(!to.exists())
            assertEquals(401, Api.download(Pairing(base, "old-token"), "/api/app/apk?code=9", to, 200_000).code)
            assertTrue(!to.exists())
            // More arrives than the PC said the file holds: cut off, nothing kept.
            val long = Api.download(Pairing(base, "good-token"), "/api/app/apk?code=9", to, 150_000)
            assertEquals(0, long.code)
            assertTrue(!to.exists())
        } finally {
            to.delete()
        }
    }

    @Test
    fun aDownloadNeverCarriesTheTokenOverPlainHttpOutsideTheTailnet() {
        val to = java.io.File.createTempFile("dispatch", ".apk")
        try {
            val before = connections
            val r = Api.download(Pairing("http://192.168.1.32:${server.localPort}", "good-token"), "/api/app/apk?code=9", to, 200_000)
            assertEquals(0, r.code)
            assertEquals(Api.Fault.BLOCKED, r.fault)
            assertEquals(before, connections)
            assertTrue(!to.exists())
        } finally {
            to.delete()
        }
    }

    @Test
    fun stateWithTheDeviceToken() {
        val r = Api.get(Pairing(base, "good-token"), "/api/state")
        assertEquals(200, r.code)
        assertEquals(1, r.json()!!.getJSONObject("dispatch").getInt("pending"))
    }

    @Test
    fun aRevokedTokenIs401() {
        val r = Api.get(Pairing(base, "old-token"), "/api/state")
        assertEquals(401, r.code)
        assertNull(r.json())
    }

    @Test
    fun dispatchPostsJsonWithTheHeaderTheServerRequires() {
        val r = Api.post(Pairing(base, "good-token"), "/api/dispatch", JSONObject().put("text", "list the projects").put("source", "voice"))
        assertEquals(200, r.code)
        assertEquals("t-9f2c1a", r.json()!!.getString("id"))
        assertEquals("application/json", lastType)
        val sent = JSONObject(lastBody)
        assertEquals("list the projects", sent.getString("text"))
        assertEquals("voice", sent.getString("source"))
    }

    @Test
    fun aRecordingIsPostedAsItIsWithTheTokenAndTheHeader() {
        val wav = Pcm.wav(ShortArray(8000) { (it % 251 - 125).toShort() })
        val r = Api.postBytes(Pairing(base, "good-token"), "/api/talk/hear", wav, "audio/wav")
        assertEquals(200, r.code)
        assertEquals("audio/wav", lastType)
        assertEquals("Bearer good-token", lastAuth)
        assertArrayEquals(wav, lastBytes)
        // What the page is handed as the "heard" event: the PC's JSON, plus the type.
        val heard = r.json()!!.put("type", "heard")
        assertEquals("list the projects", heard.getString("text"))
        assertEquals("u-1a2b3c4d", heard.getString("clip"))
    }

    @Test
    fun aRefusedRecordingCarriesThePcsReason() {
        val r = Api.postBytes(Pairing(base, "good-token"), "/api/talk/hear", Pcm.wav(ShortArray(0)), "audio/wav")
        assertEquals(400, r.code)
        assertEquals("the recording is too short to hold speech", r.json()!!.getString("error"))
    }

    @Test
    fun aRecordingFromAnUnpairedPhoneIs401() {
        assertEquals(401, Api.postBytes(Pairing(base, "old-token"), "/api/talk/hear", ByteArray(100), "audio/wav").code)
    }

    @Test
    fun aCancelledUploadEndsAtOnceAsCodeZero() {
        val call = Api.Call()
        thread(isDaemon = true) {
            Thread.sleep(300)
            call.cancel()
        }
        val began = System.nanoTime()
        val r = Api.postBytes(Pairing(base, "good-token"), "/api/slow", ByteArray(10), "audio/wav", call = call)
        assertEquals(0, r.code)
        assertTrue((System.nanoTime() - began) / 1_000_000 < 2500)
        // Cancelled before it began: nothing is sent at all.
        assertEquals(0, Api.postBytes(Pairing(base, "good-token"), "/api/talk/hear", ByteArray(100), "audio/wav", call = call).code)
    }

    @Test
    fun aReplyCarriesThePcsClock() {
        val r = Api.get(Pairing(base, "good-token"), "/api/elevate/request?id=a-1f2e3d4c")
        assertEquals(200, r.code)
        assertEquals("/api/elevate/request?id=a-1f2e3d4c", lastPath)
        assertEquals(1794736800000L, r.date)
        // A reply without a Date says so with 0, and the phone's own clock is used.
        assertEquals(0L, Api.get(Pairing(base, "good-token"), "/api/state").date)
    }

    @Test
    fun aHeldCallWaitsLongerForItsAnswerThanToConnect() {
        // Held for a second and a half by the stand-in: longer than the one second allowed for reaching the PC.
        val r = Api.get(Pairing(base, "good-token"), "/api/elevate/request?id=a-1f2e3d4c&wait=20&seen=waiting", 1000, readMs = 6000)
        assertEquals(200, r.code)
        assertEquals("waiting", r.json()!!.getString("state"))
    }

    @Test
    fun aHeldCallCanBeGivenUp() {
        val call = Api.Call()
        thread(isDaemon = true) {
            Thread.sleep(300)
            call.cancel()
        }
        val began = System.nanoTime()
        val r = Api.get(Pairing(base, "good-token"), "/api/elevate/request?id=a-1f2e3d4c&wait=20&seen=waiting", 8000, 30000, call)
        assertEquals(0, r.code)
        assertTrue((System.nanoTime() - began) / 1_000_000 < 1200)
    }

    @Test
    fun aRefusedSignatureIs403WithThePcsReason() {
        val body = JSONObject().put("id", "a-1f2e3d4c").put("signature", "MEUCIQDx")
        val r = Api.post(Pairing(base, "good-token"), "/api/elevate/approve", body)
        assertEquals(403, r.code)
        assertTrue(r.json()!!.getString("error").contains("not from a fingerprint key"))
        assertEquals("a-1f2e3d4c", JSONObject(lastBody).getString("id"))
        assertEquals("MEUCIQDx", JSONObject(lastBody).getString("signature"))
    }

    @Test
    fun theTokenIsNotSentOverPlainHttpOutsideTheTailnet() {
        // As the app runs: this machine's own address is not a tailnet address, so nothing is even connected.
        Api.allowLoopback = false
        val r = Api.get(Pairing(base, "good-token"), "/api/state", 1500)
        assertEquals(0, r.code)
        assertEquals(Api.Fault.BLOCKED, r.fault)
        assertEquals(Api.Fault.BLOCKED, Api.post(Pairing(base, "good-token"), "/api/dispatch", JSONObject().put("text", "x"), 1500).fault)
        assertEquals(Api.Fault.BLOCKED, Api.postBytes(Pairing(base, "good-token"), "/api/talk/hear", ByteArray(100), "audio/wav").fault)
        // Nor to a home address, a public name, or an address that only looks like a tailnet one.
        for (host in listOf("192.168.1.32:8766", "example.com", "100.64.0.1.example.com", "100.128.0.1:8766", "localhost:${server.localPort}")) {
            assertEquals(host, Api.Fault.BLOCKED, Api.get(Pairing("http://$host", "good-token"), "/api/state", 300).fault)
        }
        assertEquals(0, connections)
        assertEquals("", lastAuth)
        // What the tests are allowed is this machine's 127.0.0.1 and nothing wider.
        Api.allowLoopback = true
        assertEquals(Api.Fault.BLOCKED, Api.get(Pairing("http://192.168.1.32:8766", "good-token"), "/api/state", 300).fault)
        assertEquals(Api.Fault.BLOCKED, Api.get(Pairing("http://localhost:${server.localPort}", "good-token"), "/api/state", 300).fault)
        assertEquals(200, Api.get(Pairing(base, "good-token"), "/api/state").code)
    }

    @Test
    fun anUnreachablePcSaysWhy() {
        val r = Api.get(Pairing("http://127.0.0.1:1", "good-token"), "/api/state", 1500)
        assertEquals(0, r.code)
        assertEquals(Api.Fault.NO_ANSWER, r.fault)
        assertEquals(Api.Fault.NONE, Api.get(Pairing(base, "good-token"), "/api/state").fault)
    }

    @Test
    fun redirectsAreNotFollowed() {
        assertEquals(302, Api.get(Pairing(base, "good-token"), "/moved").code)
    }

    @Test
    fun anUnreachablePcIsCodeZero() {
        server.close()
        assertEquals(0, Api.get(Pairing(base, "good-token"), "/api/state", 1500).code)
    }
}
