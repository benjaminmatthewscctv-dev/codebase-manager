package com.cyberdeck.dispatch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairLinkTest {
    private val token = "Zm9vYmFyYmF6cXV4X2FiY2RlZi0xMjM0NTY3ODkwYWJjZGVm"

    private fun ok(text: String): Pairing = (PairLink.parse(text) as PairLink.Result.Ok).pairing

    @Test
    fun readsThePairingLinkThePcShows() {
        val p = ok("http://100.101.102.103:8766/pair?t=$token")
        assertEquals("http://100.101.102.103:8766", p.baseUrl)
        assertEquals(token, p.token)
        assertEquals("100.101.102.103:8766", p.host)
    }

    @Test
    fun readsALinkInsideSharedText() {
        val p = ok("Pair your phone: http://100.64.0.1:8766/pair?t=$token. Thanks")
        assertEquals("http://100.64.0.1:8766", p.baseUrl)
        assertEquals(token, p.token)
    }

    @Test
    fun codemapSchemeMeansTheSameLink() {
        assertEquals("http://100.127.255.254:8766", ok("codemap://100.127.255.254:8766/pair?t=$token").baseUrl)
    }

    @Test
    fun acceptsMagicDnsAndHttps() {
        assertEquals("http://pc.tail1234.ts.net:8766", ok("http://pc.tail1234.ts.net:8766/pair?t=$token").baseUrl)
        assertEquals("https://example.com", ok("https://example.com/pair?t=$token").baseUrl)
    }

    @Test
    fun refusesPlainHttpOutsideTheTailnet() {
        for (host in listOf("192.168.1.20", "10.0.0.5", "100.63.0.1", "100.128.0.1", "example.com", "evil-ts.net", "100.64.0.1.example.com")) {
            assertTrue(host, PairLink.parse("http://$host:8766/pair?t=$token") is PairLink.Result.NotTailnet)
            assertTrue(host, PairLink.parse("codemap://$host:8766/pair?t=$token") is PairLink.Result.NotTailnet)
        }
    }

    @Test
    fun refusesThingsThatAreNotPairingLinks() {
        for (text in listOf(
            "", "hello", "http://100.64.0.1:8766/", "http://100.64.0.1:8766/pair", "http://100.64.0.1:8766/pair?t=short",
            "http://100.64.0.1:8766/other?t=$token", "http://user@100.64.0.1:8766/pair?t=$token", "ftp://100.64.0.1/pair?t=$token",
            "http://100.64.0.1:8766/pair?x=$token",
        )) {
            assertTrue(text, PairLink.parse(text) is PairLink.Result.NotALink)
        }
        assertNull(PairLink.firstLink("no link here"))
    }

    @Test
    fun thePairedPcIsThePcOnAnyPort() {
        val pc = "http://100.101.102.103:8766"
        assertTrue(PairLink.samePc(pc, "http", "100.101.102.103"))      // the manager, and Studio's media on :8200
        assertTrue(PairLink.samePc(pc, "HTTP", "100.101.102.103"))
        assertTrue(PairLink.samePc(pc, "https", "100.101.102.103"))
        assertTrue(PairLink.samePc("http://PC.tail1234.ts.net:8766", "http", "pc.tail1234.ts.net"))
        assertTrue(PairLink.samePc("http://[fd7a:115c:a1e0::1]:8766", "http", "fd7a:115c:a1e0::1"))
        assertTrue(PairLink.samePc("http://[fd7a:115c:a1e0::1]:8766", "http", "[fd7a:115c:a1e0::1]"))
    }

    @Test
    fun otherHostsAndOtherSchemesAreNotThePc() {
        val pc = "http://100.101.102.103:8766"
        for (host in listOf("100.101.102.104", "example.com", "100.101.102.103.example.com", "")) {
            assertFalse(host, PairLink.samePc(pc, "http", host))
            assertFalse(host, PairLink.samePc(pc, "https", host))
        }
        assertFalse(PairLink.samePc(pc, "http", null))
        assertFalse(PairLink.samePc(pc, null, "100.101.102.103"))
        assertFalse(PairLink.samePc(pc, "ftp", "100.101.102.103"))
        assertFalse(PairLink.samePc(pc, "file", "100.101.102.103"))
        // a PC paired over https is never asked over plain http, on any port
        assertFalse(PairLink.samePc("https://example.com", "http", "example.com"))
        assertTrue(PairLink.samePc("https://example.com", "https", "example.com"))
        assertFalse(PairLink.samePc("not a url", "http", "100.101.102.103"))
    }
}
