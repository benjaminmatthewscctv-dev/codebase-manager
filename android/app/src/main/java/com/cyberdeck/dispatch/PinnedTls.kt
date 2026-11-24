package com.cyberdeck.dispatch

import android.annotation.SuppressLint
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSession
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/**
 * HTTPS to the PC on the home network. The PC has a certificate it made for itself, so no certificate authority
 * vouches for it, and its address changes, so its name proves nothing. What proves it is the pin: the SHA-256 of that
 * one certificate, which the PC told this phone over a connection that was already trusted.
 *
 * So for these connections, and only these, the usual two checks are replaced by one: the server's own certificate
 * must be exactly the pinned one. It is set on the single connection that asked for it ([apply]); the process-wide
 * defaults are never touched, and every other https connection is checked the ordinary way.
 *
 * A certificate that does not match fails the TLS handshake. Nothing of the request has been sent at that point:
 * not the path, not the token.
 */
object PinnedTls {
    /**
     * Trusts exactly one certificate. Android's lint warns about hand-written trust managers because the usual one
     * accepts everything; this one accepts less than the system's would.
     */
    @SuppressLint("CustomX509TrustManager")
    class Trust(pin: String) : X509TrustManager {
        private val pin: String = Routes.pin(pin) ?: throw IllegalArgumentException("not a pin")

        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            // The first certificate is the server's own. Whatever else it sends along is of no interest.
            val leaf = chain?.firstOrNull() ?: throw CertificateException("the server showed no certificate")
            if (!Routes.pinMatches(pin, leaf.encoded)) throw CertificateException("this is not the PC's certificate")
        }

        /** This app is never the server. */
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            throw CertificateException("not for checking clients")
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }

    /**
     * The name in the certificate is not looked at, because the PC's address changes. Instead of saying yes to
     * everything, it says yes only when the connection's other end showed the pinned certificate, so it is of no
     * use on any other connection even if it were put there by mistake.
     */
    class SameCertificate(pin: String) : HostnameVerifier {
        private val pin: String = Routes.pin(pin) ?: throw IllegalArgumentException("not a pin")

        override fun verify(hostname: String?, session: SSLSession?): Boolean = try {
            Routes.pinMatches(pin, session?.peerCertificates?.firstOrNull()?.encoded)
        } catch (e: Exception) {
            false       // nobody on the other end has shown a certificate
        }
    }

    private class Kit(val pin: String, val sockets: SSLSocketFactory, val names: HostnameVerifier)

    // The last pin's factory is kept, so connections made with it can be reused. A new pin gets a new factory, and
    // with it new connections: none made under the old pin is ever handed a request meant for the new one.
    @Volatile private var kit: Kit? = null

    private fun kit(pin: String): Kit {
        val want = Routes.pin(pin) ?: throw IllegalArgumentException("not a pin")
        kit?.let { if (it.pin == want) return it }
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(Trust(want)), null)
        return Kit(want, context.socketFactory, SameCertificate(want)).also { kit = it }
    }

    /** Hold this one connection to the pin. Call before it connects. */
    fun apply(connection: HttpsURLConnection, pin: String) {
        val k = kit(pin)
        connection.sslSocketFactory = k.sockets
        connection.hostnameVerifier = k.names
    }
}
