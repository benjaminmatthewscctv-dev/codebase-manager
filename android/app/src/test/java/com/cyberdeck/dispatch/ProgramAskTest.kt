package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProgramAskTest {
    private fun state(crew: String) = JSONObject("""{"crew":$crew}""")

    @Test
    fun theWaitingRequestsAreReadFromTheState() {
        val asks = ProgramAsk.waiting(state("""{"running":1,"asks":["p-1a2b3c4d","p-00000001"]}"""))!!
        assertEquals(listOf("p-1a2b3c4d", "p-00000001"), asks.toList())
    }

    @Test
    fun anOlderPcThatSaysNothingIsNotTheSameAsNoneWaiting() {
        assertNull(ProgramAsk.waiting(null))
        assertNull(ProgramAsk.waiting(JSONObject("{}")))
        assertNull(ProgramAsk.waiting(state("""{"running":0}""")))
        assertTrue(ProgramAsk.waiting(state("""{"asks":[]}"""))!!.isEmpty())
        assertTrue(ProgramAsk.waiting(state("""{"asks":null}"""))!!.isEmpty())
        // A count of them is not a list of them.
        assertTrue(ProgramAsk.waiting(state("""{"asks":2}"""))!!.isEmpty())
    }

    @Test
    fun whatIsNotAnIdIsLeftOutAndARepeatCountsOnce() {
        val asks = ProgramAsk.waiting(
            state("""{"asks":["a-1a2b3c4d","p-XYZ",7,null,{"id":"p-1a2b3c4d"},"p-00000001","p-00000001","p-000000012"]}""")
        )!!
        assertEquals(listOf("p-00000001"), asks.toList())
    }

    @Test
    fun aRequestIdIsPAndEightHexDigits() {
        assertTrue(ProgramAsk.isId("p-0a1b2c3d"))
        for (bad in listOf(null, "", "p-", "p-0A1B2C3D", "a-0a1b2c3d", "p-0a1b2c3", "p-0a1b2c3d ", "p-0a1b2c3d/x")) {
            assertFalse(bad ?: "null", ProgramAsk.isId(bad))
        }
    }
}
