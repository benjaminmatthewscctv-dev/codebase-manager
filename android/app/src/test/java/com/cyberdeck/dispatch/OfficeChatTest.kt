package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OfficeChatTest {
    /** /api/office as the PC sends it: the chat is the top-level "comms", newest first. */
    private val office = JSONObject(
        """{"lounge":{"enabled":true,"ideas":[]},
            "comms":[
              {"id":"msg-3","at":1030.5,"from":"Vega","to":"Atlas","executor":"lounge","kind":"lounge","text":"Atlas, check the trace."},
              {"id":"msg-2","at":1020.0,"from":"Nova","to":"Owner","executor":"lounge","kind":"lounge","text":"On it. The shader is done.","reply_to":"msg-1"},
              {"id":"msg-1","at":1010.0,"from":"device:phone","to":"Office","executor":"owner","kind":"owner","text":"How is the shader?"},
              {"id":"msg-0","at":1000.0,"from":"Koda","to":"Owner","executor":"lounge","kind":"lounge","text":"An older line to you."},
              {"at":990.0,"from":"Atlas","to":"Office","executor":"claude","kind":"task","text":"running (a task)","task_id":"t1"}
            ]}"""
    )

    @Test
    fun theAnswerIsTheLineMarkedAsReplyingToOurs() {
        val line = OfficeChat.reply(office, "msg-1", 1010.0)
        assertNotNull(line)
        assertEquals("Nova", line!!.from)
        assertEquals("Nova: On it. The shader is done.", line.spoken())
    }

    @Test
    fun noAnswerYetIsNull() {
        val waiting = JSONObject(
            """{"comms":[
                 {"id":"msg-1","at":1010.0,"from":"device:phone","to":"Office","executor":"owner","kind":"owner","text":"Hello?"},
                 {"id":"msg-0","at":1000.0,"from":"Koda","to":"Owner","executor":"lounge","kind":"lounge","text":"An older line to you."}
               ]}"""
        )
        assertNull(OfficeChat.reply(waiting, "msg-1", 1010.0))
        assertNull(OfficeChat.reply(null, "msg-1", 1010.0))
        assertNull(OfficeChat.reply(JSONObject("""{"lounge":{"messages":[]}}"""), "msg-1", 1010.0))
    }

    @Test
    fun aPcThatDoesNotMarkAnswersGivesTheNewestLineToTheOwnerAfterOurs() {
        val unmarked = JSONObject(
            """{"comms":[
                 {"id":"msg-4","at":1040.0,"from":"Atlas","to":"owner","executor":"lounge","kind":"research","text":"Second answer."},
                 {"id":"msg-3","at":1030.0,"from":"Vega","to":"Atlas","executor":"lounge","kind":"lounge","text":"Not for the owner."},
                 {"id":"msg-2","at":1020.0,"from":"Nova","to":"Owner","executor":"lounge","kind":"lounge","text":"First answer."},
                 {"id":"msg-1","at":1010.0,"from":"device:phone","to":"Office","executor":"owner","kind":"owner","text":"Hello?"}
               ]}"""
        )
        assertEquals("Second answer.", OfficeChat.reply(unmarked, "msg-1", 1010.0)!!.text)
    }

    @Test
    fun theOwnersOwnLineAndNoticesAreNeverTheAnswer() {
        val own = JSONObject(
            """{"comms":[
                 {"id":"msg-3","at":1030.0,"from":"Dispatcher","to":"Owner","executor":"lounge","kind":"trophy","notice":true,"text":"credited a cup"},
                 {"id":"msg-2","at":1020.0,"from":"device:phone","to":"Owner","executor":"owner","kind":"owner","text":"me again","reply_to":"msg-1"},
                 {"id":"msg-1","at":1010.0,"from":"device:phone","to":"Office","executor":"owner","kind":"owner","text":"Hello?"}
               ]}"""
        )
        assertNull(OfficeChat.reply(own, "msg-1", 1010.0))
    }

    private val state = JSONObject(
        """{"office":{"running":0,"to_owner":[
              {"id":"msg-9","at":2020.0,"from":"Vega","text":"Second."},
              {"id":"msg-8","at":2010.0,"from":"Nova","text":"First."},
              {"id":"bad id!","at":2030.0,"from":"<b>x</b>","text":"Odd sender."},
              {"id":"msg-7","at":2000.0,"from":"Koda","text":""}
           ]}}"""
    )

    @Test
    fun linesToTheOwnerAreReadOldestFirst() {
        val lines = OfficeChat.toOwner(state)!!
        assertEquals(listOf("First.", "Second.", "Odd sender."), lines.map { it.text })
        assertEquals("", lines[2].from)                      // a name that is not a name is not shown
        assertEquals("at-2030", lines[2].id)                 // nor is an id that is not one used
        assertEquals("Odd sender.", lines[2].spoken())
    }

    @Test
    fun anOlderPcListsNoLinesToTheOwner() {
        assertNull(OfficeChat.toOwner(JSONObject("""{"office":{"running":1}}""")))
        assertNull(OfficeChat.toOwner(null))
    }

    @Test
    fun theFirstLookOnlyRecordsWhatIsThere() {
        val lines = OfficeChat.toOwner(state)!!
        val (fresh, seen) = OfficeChat.fresh(lines, null)
        assertTrue(fresh.isEmpty())
        assertEquals(2030.0, seen, 0.0)
    }

    @Test
    fun onlyLinesNewerThanTheLastSeenAreFresh() {
        val lines = OfficeChat.toOwner(state)!!
        val (fresh, seen) = OfficeChat.fresh(lines, 2010.0)
        assertEquals(listOf("Second.", "Odd sender."), fresh.map { it.text })
        assertEquals(2030.0, seen, 0.0)
        val (none, same) = OfficeChat.fresh(lines, 2030.0)
        assertTrue(none.isEmpty())
        assertEquals(2030.0, same, 0.0)
        // an empty list (the chat was cleared) never moves the mark back
        assertEquals(2030.0, OfficeChat.fresh(emptyList(), 2030.0).second, 0.0)
    }

    @Test
    fun longLinesAreCut() {
        val long = JSONObject("""{"office":{"to_owner":[{"id":"m","at":5.0,"from":"Nova","text":"${"x".repeat(900)}"}]}}""")
        assertEquals(600, OfficeChat.toOwner(long)!![0].text.length)
    }
}
