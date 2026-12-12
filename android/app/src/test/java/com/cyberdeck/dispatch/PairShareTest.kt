package com.cyberdeck.dispatch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Text shared to the app before it is paired goes on to the pairing screen; anything else opens that screen empty. */
class PairShareTest {
    private val send = "android.intent.action.SEND"
    private val link = "http://100.64.0.1:8766/pair?t=Zm9vYmFyYmF6cXV4X2FiY2RlZi0xMjM0NTY3ODkw"

    @Test
    fun aSharedLinkIsPassedOn() {
        assertEquals(link, PairActivity.sharedText(send, "  $link \n"))
        assertEquals("Pair your phone: $link", PairActivity.sharedText(send, "Pair your phone: $link"))
        // what was shared is what fills the field: the pairing screen finds the link in it
        assertEquals(link, PairLink.firstLink(PairActivity.sharedText(send, "Pair your phone: $link")))
    }

    @Test
    fun nothingSharedIsNothingToPassOn() {
        assertNull(PairActivity.sharedText(send, null))
        assertNull(PairActivity.sharedText(send, "   "))
    }

    @Test
    fun onlyAShareCarriesText() {
        assertNull(PairActivity.sharedText("android.intent.action.MAIN", link))
        assertNull(PairActivity.sharedText("android.intent.action.VIEW", link))
        assertNull(PairActivity.sharedText(null, link))
    }
}
