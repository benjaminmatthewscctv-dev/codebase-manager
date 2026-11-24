package com.cyberdeck.dispatch

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.file.Files
import java.security.KeyStore
import java.security.cert.CertificateException
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.concurrent.atomic.AtomicInteger
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import kotlin.concurrent.thread

/**
 * The check that stands in for a certificate authority on the home network: exactly the pinned certificate, and
 * nothing sent to anyone who shows another.
 *
 * The first tests use two fixed certificates. The rest run Api against a real TLS server on this machine, with a
 * certificate made for the run by the JDK's keytool (they are skipped where there is no keytool).
 */
class PinnedTlsTest {
    // Two self-signed test certificates (EC P-256, CN "test pinned" and CN "test other"). Nothing trusts them, and
    // their keys are not kept here: only what a server would show is needed.
    private val pinnedPem = """
        -----BEGIN CERTIFICATE-----
        MIIBgTCCASegAwIBAgIUGottzs4sIyaFgGr6GzQNmo+mtRQwCgYIKoZIzj0EAwIw
        FjEUMBIGA1UEAwwLdGVzdCBwaW5uZWQwHhcNMjYxMTE4MTU1MjE0WhcNMzYxMTE1
        MTU1MjE0WjAWMRQwEgYDVQQDDAt0ZXN0IHBpbm5lZDBZMBMGByqGSM49AgEGCCqG
        SM49AwEHA0IABAIXHl0QFvO/ksB1KzKtgexkB45MIraw9kA/Wts50HXQvNd7HOQg
        zstRrxljVfu0GsjM4yB0Ew8fw8xYXlNyl2GjUzBRMB0GA1UdDgQWBBQtwm15iZdE
        KzCI+imSBbCxaBKUjjAfBgNVHSMEGDAWgBQtwm15iZdEKzCI+imSBbCxaBKUjjAP
        BgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0gAMEUCIFa5aZkPoshLdDv/Js9n
        VbNVpSdxTi/BepnzBClZG5jsAiEAo+YsjRaRgCYxyjpoEwhOwyUSz+nvNaRtNktU
        smdUfII=
        -----END CERTIFICATE-----
    """.trimIndent()
    private val pinnedSha256 = "e70ea102d18ef4f53cce00424e9387340c46ed67772519e6cf99560af311ee09"
    private val otherPem = """
        -----BEGIN CERTIFICATE-----
        MIIBfzCCASWgAwIBAgIUd0eZby+cbGJdT7+p+rRmkQqb7bwwCgYIKoZIzj0EAwIw
        FTETMBEGA1UEAwwKdGVzdCBvdGhlcjAeFw0yNjExMTgxNTUyMTRaFw0zNjExMTUx
        NTUyMTRaMBUxEzARBgNVBAMMCnRlc3Qgb3RoZXIwWTATBgcqhkjOPQIBBggqhkjO
        PQMBBwNCAARVBazGkbGlQZbkP31rApZvyxp+58aCw9gTclnqJSsXc7jB684l2Fpp
        mSAC99PwWCbvRr9xomRGc7tYoNI/jG6bo1MwUTAdBgNVHQ4EFgQUhsxp76Ozoyo3
        5WSroul60+qhYRAwHwYDVR0jBBgwFoAUhsxp76Ozoyo35WSroul60+qhYRAwDwYD
        VR0TAQH/BAUwAwEB/zAKBggqhkjOPQQDAgNIADBFAiADgh9TeuuvZuVvGCu1aKEg
        ATAFZbuiKMcRIAomjFf1TgIhAKsc6nvu81dBqV5WHwx0BDrpUte7daBI6tSE20fF
        O+PW
        -----END CERTIFICATE-----
    """.trimIndent()

    private fun certificate(pem: String): X509Certificate =
        CertificateFactory.getInstance("X.509").generateCertificate(ByteArrayInputStream(pem.toByteArray())) as X509Certificate

    private fun refused(block: () -> Unit) {
        try {
            block()
            fail("expected the certificate to be refused")
        } catch (e: CertificateException) {
            // refused, as it must be
        }
    }

    // ------------------------------------------------------------------ the check itself

    @Test
    fun thePinIsTheShaOfTheCertificateAsThePcWorksItOut() {
        assertEquals(pinnedSha256, Routes.sha256(certificate(pinnedPem).encoded))
    }

    @Test
    fun exactlyThePinnedCertificateIsTrusted() {
        val trust = PinnedTls.Trust(pinnedSha256)
        val pinned = certificate(pinnedPem)
        val other = certificate(otherPem)
        trust.checkServerTrusted(arrayOf(pinned), "ECDHE_ECDSA")
        trust.checkServerTrusted(arrayOf(pinned), null)
        // What a server sends after its own certificate does not matter either way.
        trust.checkServerTrusted(arrayOf(pinned, other), "ECDHE_ECDSA")
        refused { trust.checkServerTrusted(arrayOf(other), "ECDHE_ECDSA") }
        // The pinned certificate has to be the server's own, not something it carries along.
        refused { trust.checkServerTrusted(arrayOf(other, pinned), "ECDHE_ECDSA") }
        refused { trust.checkServerTrusted(emptyArray(), "ECDHE_ECDSA") }
        refused { trust.checkServerTrusted(null, "ECDHE_ECDSA") }
        // It vouches for no client and names no authority.
        refused { trust.checkClientTrusted(arrayOf(pinned), "EC") }
        assertEquals(0, trust.acceptedIssuers.size)
    }

    @Test
    fun aPinInCapitalsIsTheSamePin() {
        PinnedTls.Trust(pinnedSha256.uppercase()).checkServerTrusted(arrayOf(certificate(pinnedPem)), "ECDHE_ECDSA")
    }

    @Test
    fun somethingThatIsNotAPinMakesNoCheckAtAll() {
        for (bad in listOf("", "e70ea102", pinnedSha256 + "00", "g".repeat(64))) {
            try {
                PinnedTls.Trust(bad)
                fail("accepted \"$bad\" as a pin")
            } catch (e: IllegalArgumentException) {
                // no trust manager exists for it, so no connection can be made with it
            }
        }
    }

    // ------------------------------------------------------------------ Api against a real TLS server

    private class Identity(val context: SSLContext, val sha256: String)

    private lateinit var workDir: File
    private var server: ServerSocket? = null
    private val requests = AtomicInteger()          // requests whose head arrived in full
    private val bytesSeen = AtomicInteger()         // bytes of any request that arrived at all
    private val handled = AtomicInteger()           // connections the server has finished with, one way or another
    @Volatile private var lastAuth = ""

    @Before
    fun setUp() {
        workDir = Files.createTempDirectory("dispatch-tls").toFile()
    }

    @After
    fun tearDown() {
        server?.close()
        workDir.deleteRecursively()
    }

    /** A new key and self-signed certificate, as the PC makes its own once. */
    private fun identity(name: String): Identity {
        val keytool = File(System.getProperty("java.home"), "bin").listFiles { f -> f.name == "keytool" || f.name == "keytool.exe" }?.firstOrNull()
        assumeTrue("no keytool in this JDK", keytool != null)
        val store = File(workDir, "$name.p12")
        val made = ProcessBuilder(
            keytool!!.path, "-genkeypair", "-alias", "pc", "-keyalg", "EC", "-keysize", "256", "-dname", "CN=$name",
            "-validity", "30", "-storetype", "PKCS12", "-keystore", store.path, "-storepass", "changeit",
        ).redirectErrorStream(true).start()
        made.inputStream.readBytes()
        assumeTrue("keytool could not make a certificate", made.waitFor() == 0 && store.isFile)
        val keys = KeyStore.getInstance("PKCS12")
        store.inputStream().use { keys.load(it, "changeit".toCharArray()) }
        val managers = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm())
        managers.init(keys, "changeit".toCharArray())
        val context = SSLContext.getInstance("TLS")
        context.init(managers.keyManagers, null, null)
        return Identity(context, Routes.sha256(keys.getCertificate("pc").encoded))
    }

    /** An https stand-in for the PC's home-network listener. -> its address. */
    private fun serve(identity: Identity): String {
        val socket = identity.context.serverSocketFactory.createServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        server = socket
        thread(isDaemon = true) {
            try {
                while (true) socket.accept().use { answer(it) }
            } catch (e: Exception) {
                // the test closed the server
            }
        }
        return "https://127.0.0.1:${socket.localPort}"
    }

    private fun answer(socket: Socket) {
        try {
            val input = socket.getInputStream()
            val head = StringBuilder()
            while (!head.endsWith("\r\n\r\n")) {
                val b = input.read()        // fails here when the phone's side breaks off the handshake
                if (b < 0) return
                bytesSeen.incrementAndGet()
                head.append(b.toChar())
            }
            requests.incrementAndGet()
            lastAuth = head.lines().firstOrNull { it.startsWith("Authorization:", ignoreCase = true) }?.substringAfter(':')?.trim().orEmpty()
            val body = """{"host":"PC","routes":[]}""".toByteArray()
            socket.getOutputStream().apply {
                write("HTTP/1.1 200 OK\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n".toByteArray())
                write(body)
                flush()
            }
        } catch (e: Exception) {
            // no request ever arrived on this connection
        } finally {
            handled.incrementAndGet()
        }
    }

    /** Wait until the server has finished with n connections, so "it saw nothing" is said after it has looked. */
    private fun settled(n: Int) {
        val until = System.nanoTime() + 5_000_000_000L
        while (handled.get() < n && System.nanoTime() < until) Thread.sleep(10)
        assertTrue("the server is still busy with a connection", handled.get() >= n)
    }

    @Test
    fun thePinnedPcIsReachedAndGetsTheToken() {
        val pc = identity("pc")
        val base = serve(pc)
        val r = Api.get(Pairing(base, "good-token", pc.sha256), Routes.PATH, 3000)
        assertEquals(200, r.code)
        assertEquals(Api.Fault.NONE, r.fault)
        assertTrue(Routes.parse(r.json())!!.routes.isEmpty())
        assertEquals("Bearer good-token", lastAuth)
        // Its name is not looked at (the certificate says "pc", the address is 127.0.0.1): the pin is the whole check.
        assertEquals(1, requests.get())
    }

    @Test
    fun anotherCertificateAtThePcsAddressGetsNothing() {
        val impostor = identity("impostor")
        val base = serve(impostor)
        val r = Api.get(Pairing(base, "good-token", pinnedSha256), Routes.PATH, 3000)
        assertEquals(0, r.code)
        assertEquals(Api.Fault.NOT_TRUSTED, r.fault)
        settled(1)
        // Not one byte of a request: no path, no token. The connection ended inside the handshake.
        assertEquals(0, requests.get())
        assertEquals(0, bytesSeen.get())
        assertEquals("", lastAuth)
        // A POST is no different: its body never leaves either.
        val posted = Api.post(Pairing(base, "good-token", pinnedSha256), "/api/dispatch", org.json.JSONObject().put("text", "x"), 3000)
        assertEquals(0, posted.code)
        assertEquals(Api.Fault.NOT_TRUSTED, posted.fault)
        settled(2)
        assertEquals(0, bytesSeen.get())
    }

    @Test
    fun withoutAPinTheSystemsCheckAppliesAndRefusesASelfMadeCertificate() {
        val pc = identity("pc")
        val base = serve(pc)
        val r = Api.get(Pairing(base, "good-token"), Routes.PATH, 3000)
        assertEquals(0, r.code)
        assertEquals(Api.Fault.NOT_TRUSTED, r.fault)
        settled(1)
        assertEquals(0, bytesSeen.get())
    }

    @Test
    fun pinningOneConnectionChangesNothingForTheRest() {
        val sockets = HttpsURLConnection.getDefaultSSLSocketFactory()
        val names = HttpsURLConnection.getDefaultHostnameVerifier()
        val pc = identity("pc")
        val base = serve(pc)
        assertEquals(200, Api.get(Pairing(base, "good-token", pc.sha256), Routes.PATH, 3000).code)
        assertSame(sockets, HttpsURLConnection.getDefaultSSLSocketFactory())
        assertSame(names, HttpsURLConnection.getDefaultHostnameVerifier())
        // So the very next connection without a pin is refused again, to the same server.
        assertEquals(Api.Fault.NOT_TRUSTED, Api.get(Pairing(base, "good-token"), Routes.PATH, 3000).fault)
    }

    @Test
    fun aNewPinIsNotServedByAConnectionMadeUnderTheOldOne() {
        val pc = identity("pc")
        val base = serve(pc)
        assertEquals(200, Api.get(Pairing(base, "good-token", pc.sha256), Routes.PATH, 3000).code)
        settled(1)
        val before = bytesSeen.get()
        assertEquals(Api.Fault.NOT_TRUSTED, Api.get(Pairing(base, "good-token", pinnedSha256), Routes.PATH, 3000).fault)
        settled(2)
        assertEquals(before, bytesSeen.get())
        assertEquals(200, Api.get(Pairing(base, "good-token", pc.sha256), Routes.PATH, 3000).code)
    }

    @Test
    fun theNameCheckSaysYesOnlyToTheSessionThatShowedThePinnedCertificate() {
        val pc = identity("pc")
        val base = serve(pc)
        val port = base.substringAfterLast(':').toInt()
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(PinnedTls.Trust(pc.sha256)), null)
        (context.socketFactory.createSocket("127.0.0.1", port) as javax.net.ssl.SSLSocket).use { s ->
            s.startHandshake()
            assertTrue(PinnedTls.SameCertificate(pc.sha256).verify("anything.example", s.session))
            assertFalse(PinnedTls.SameCertificate(pinnedSha256).verify("127.0.0.1", s.session))
        }
        assertFalse(PinnedTls.SameCertificate(pc.sha256).verify("127.0.0.1", null))
    }

    @Test
    fun aPinOnAPlainHttpAddressIsAMistakeAndNothingIsSent() {
        val plain = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        server = plain
        val seen = AtomicInteger()
        thread(isDaemon = true) {
            try {
                while (true) plain.accept().use { seen.incrementAndGet() }
            } catch (e: Exception) {
                // closed
            }
        }
        Api.allowLoopback = true
        try {
            val r = Api.get(Pairing("http://127.0.0.1:${plain.localPort}", "good-token", pinnedSha256), Routes.PATH, 2000)
            assertEquals(0, r.code)
            assertEquals(Api.Fault.BLOCKED, r.fault)
            assertEquals(0, seen.get())
        } finally {
            Api.allowLoopback = false
        }
    }
}
