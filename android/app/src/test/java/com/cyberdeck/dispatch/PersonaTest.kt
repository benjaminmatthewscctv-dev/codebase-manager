package com.cyberdeck.dispatch

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PersonaTest {
    private fun state(json: String) = JSONObject(json)

    @Test
    fun nameIsReadFromTheState() {
        assertEquals("Dispatch", Persona.name(state("""{"persona":{"name":"Dispatch","greet":true}}""")))
        assertEquals("Mr. O'Neil-2", Persona.name(state("""{"persona":{"name":" Mr. O'Neil-2 "}}""")))
    }

    @Test
    fun aMissingOrOddNameIsNoName() {
        assertNull(Persona.name(null))
        assertNull(Persona.name(state("""{"dispatch":{}}""")))
        assertNull(Persona.name(state("""{"persona":{"name":null}}""")))
        assertNull(Persona.name(state("""{"persona":{"name":""}}""")))
        assertNull(Persona.name(state("""{"persona":{"name":"<b>x</b>"}}""")))
        assertNull(Persona.name(state("""{"persona":{"name":"${"a".repeat(25)}"}}""")))
    }

    @Test
    fun meIsTheDeviceThePcSaysWeAre() {
        assertEquals("device:phone", Persona.me(state("""{"you":"device:phone"}""")))
        assertEquals("", Persona.me(state("""{"you":"local"}""")))
        assertEquals("", Persona.me(state("""{"you":null}""")))
        assertEquals("", Persona.me(state("""{"you":"device:"}""")))
        assertEquals("", Persona.me(state("""{}""")))
        assertEquals("", Persona.me(null))
    }

    private val tasks = JSONArray(
        """[
        {"id":"t-000005","state":"running","actor":"device:phone"},
        {"id":"t-000004","state":"done","actor":"device:phone"},
        {"id":"t-000003","state":"failed","actor":"device:phone"},
        {"id":"t-000002","state":"done","actor":"local"},
        {"id":"t-000001","state":"done","actor":"device:tablet"},
        {"id":"bad id!","state":"done","actor":"device:phone"},
        {"id":"t-000000","state":"denied","actor":"device:phone"}
        ]"""
    )

    @Test
    fun theFirstLookOnlyRecords() {
        val (fresh, now) = Persona.ended(tasks, "device:phone", null)
        assertTrue(fresh.isEmpty())
        assertEquals(setOf("t-000004", "t-000003"), now)
    }

    @Test
    fun onlyThisPhonesNewlyEndedTasksAreFresh() {
        val (fresh, now) = Persona.ended(tasks, "device:phone", setOf("t-000003"))
        assertEquals(listOf("t-000004"), fresh.map { it.id })
        assertEquals(false, fresh[0].failed)
        assertEquals(setOf("t-000004", "t-000003"), now)

        val (again, _) = Persona.ended(tasks, "device:phone", now)
        assertTrue(again.isEmpty())

        val (failed, _) = Persona.ended(tasks, "device:phone", emptySet())
        assertEquals(listOf("t-000004" to false, "t-000003" to true), failed.map { it.id to it.failed })
    }

    @Test
    fun withoutAnIdentityNothingIsOurs() {
        val (fresh, now) = Persona.ended(tasks, "", emptySet())
        assertTrue(fresh.isEmpty() && now.isEmpty())
        val (none, empty) = Persona.ended(null, "device:phone", emptySet())
        assertTrue(none.isEmpty() && empty.isEmpty())
    }

    @Test
    fun theSpokenReportComesFirst() {
        val t = JSONObject("""{"spoken":"It boots, then loads your settings.","result":"## Report\n- `setup()` runs"}""")
        assertEquals("It boots, then loads your settings.", Persona.spoken(t))
    }

    @Test
    fun aDirectReplyIsShownAsItIs() {
        val t = JSONObject("""{"spoken":null,"result":"Biscuit, of course.","plan":{"kind":"reply"}}""")
        assertEquals("Biscuit, of course.", Persona.spoken(t))
    }

    @Test
    fun aWrittenReportLosesItsMarkupAndIsCut() {
        val t = JSONObject("""{"result":"## Report\n\n- **File:** `talk.py`\n- it builds   the bundle","plan":{"kind":"agent"}}""")
        assertEquals("Report - File: talk.py - it builds the bundle", Persona.spoken(t))
        assertEquals("Report - F", Persona.spoken(t, 10))
        assertEquals("", Persona.spoken(JSONObject("""{"result":null}""")))
    }

    @Test
    fun aFailureIsTheErrorOrElseTheStatus() {
        assertEquals("agent timed out", Persona.failure(JSONObject("""{"error":"agent timed out","status":"Failed: x"}""")))
        assertEquals("Failed: no plan", Persona.failure(JSONObject("""{"error":null,"status":"Failed: no plan"}""")))
    }
}
