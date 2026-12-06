package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Base64

class AdminRequestTest {
    /** The example in the contract between the PC and the app, with a nonce and a reason filled in. */
    private val plain = """{"asked_by":"local","command":"Restart-Service Spooler","cwd":"D:\\x","exp":1795013900,""" +
        """"host":"LAPTOP-R4UVUE36","id":"a-1f2e3d4c","nonce":"00112233445566778899aabbccddeeff",""" +
        """"reason":"the print queue is stuck","task":"t-abc123","timeout":600,"v":1}"""

    /**
     * Written by the PC's own code (json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)) for a
     * command with quotes, backslashes, a Windows line end, a tab, control characters, accented and Japanese letters,
     * a character outside the basic plane, a line separator and a right-to-left override. Kept as base64 of its
     * UTF-8 bytes so that no editor or compiler can alter it.
     */
    private val awkward = utf8(
        "eyJhc2tlZF9ieSI6ImxvY2FsIiwiY29tbWFuZCI6IldyaXRlLUhvc3QgXCJow6lsbG9cIlxyXG5cdEdldC1JdGVtICdDOlxcVGVtcFxceCcgIyBc" +
            "dTAwMDEgfyDml6XmnKwg8J+YgCDigKgg4oCuIDwvYT4gXGJcZi8iLCJjd2QiOiJEOlxceCIsImV4cCI6MTc5NTAxMzkwMCwiaG9zdCI6IkxB" +
            "UFRPUC1SNFVWVUUzNiIsImlkIjoiYS0xZjJlM2Q0YyIsIm5vbmNlIjoiMDAxMTIyMzM0NDU1NjY3Nzg4OTlhYWJiY2NkZGVlZmYiLCJyZWFz" +
            "b24iOiLigKYgd2h5IiwidGFzayI6bnVsbCwidGltZW91dCI6NjAwLCJ2IjoxfQ=="
    )
    private val awkwardCommand = utf8(
        "V3JpdGUtSG9zdCAiaMOpbGxvIg0KCUdldC1JdGVtICdDOlxUZW1wXHgnICMgASB/IOaXpeacrCDwn5iAIOKAqCDigK4gPC9hPiAIDC8="
    )

    private fun utf8(base64: String) = String(Base64.getDecoder().decode(base64), Charsets.UTF_8)

    /** The plain request with one part of its text replaced. */
    private fun with(old: String, new: String): String {
        assertTrue("the test's own text has changed", plain.contains(old))
        return plain.replace(old, new)
    }

    // ------------------------------------------------------------------ what is shown

    @Test
    fun everythingShownComesOutOfTheSignedText() {
        val r = AdminRequest.parse(plain)!!
        assertEquals(plain, r.signed)
        assertEquals("a-1f2e3d4c", r.id)
        assertEquals("Restart-Service Spooler", r.command)
        assertEquals("LAPTOP-R4UVUE36", r.host)
        assertEquals("D:\\x", r.cwd)
        assertEquals("the print queue is stuck", r.reason)
        assertEquals("local", r.askedBy)
        assertEquals("t-abc123", r.task)
        assertEquals(1795013900L, r.exp)
    }

    // ------------------------------------------------------------------ a request for the desktop is not a command

    /** As cbm/desktop.py writes it, inside the same signed form as a command. */
    private val desktopLine = "# DESKTOP CONTROL, NOT A COMMAND: approving lets an agent (qwen2.5-coder:14b, job t-abc123) " +
        "see this PC's screen and use its mouse and keyboard as you for 10 minute(s). Nothing is run as administrator."

    @Test
    fun aDesktopRequestIsReadAsAGrantFromTheSignedText() {
        val r = AdminRequest.parse(with("Restart-Service Spooler", desktopLine))!!
        assertEquals("desktop", r.grant)
        assertEquals(desktopLine, r.command)
        assertEquals("desktop", AdminRequest.grantOf(desktopLine))
    }

    @Test
    fun aCommandIsNeverReadAsAGrant() {
        assertNull(AdminRequest.parse(plain)!!.grant)
        assertNull(AdminRequest.parse(awkward)!!.grant)
        assertNull(AdminRequest.grantOf("Restart-Service Spooler # DESKTOP CONTROL, NOT A COMMAND: x"))
        assertNull(AdminRequest.grantOf("# desktop control, not a command: x"))
        assertNull(AdminRequest.grantOf("#DESKTOP CONTROL, NOT A COMMAND: x"))
    }

    @Test
    fun aCommandCannotBorrowTheDesktopWordingByCarryingMoreLines() {
        // The PC writes a line end inside text as \n; in the request it is a second line, which would run.
        val two = AdminRequest.parse(with("Restart-Service Spooler", desktopLine + "\\nRemove-Item D:\\\\x -Recurse"))!!
        assertTrue(two.command.contains('\n'))
        assertNull(two.grant)
        for (hidden in listOf("\r", "\n", "\t", "\u2028", "\u2029", "\u0085", "\u000B", "\u000C", "\u202E", "\u0000", "\u200B")) {
            assertNull("with U+" + hidden[0].code.toString(16), AdminRequest.grantOf(desktopLine + hidden + "Remove-Item x"))
        }
    }

    @Test
    fun thePcsOwnWritingOfAnAwkwardCommandIsReadBackExactly() {
        val r = AdminRequest.parse(awkward)!!
        assertEquals(awkward, r.signed)
        assertEquals(awkwardCommand, r.command)
        assertEquals("\u2026 why", r.reason)
        assertNull(r.task)
    }

    /**
     * The two `signed` texts the PC itself produced as reference (cbm/elevate.py), as base64 of their UTF-8 bytes.
     * The PC's form is the reference: both have to be read as they are, shown, and handed back for signing unchanged.
     */
    private val pcPlain = utf8(
        "eyJhc2tlZF9ieSI6ImxvY2FsIiwiY29tbWFuZCI6IlJlc3RhcnQtU2VydmljZSBTcG9vbGVyIiwiY3dkIjoiRDpcXHNhbGF2YWdlXFx4IiwiZXhw" +
            "IjoxNzk1MDEzOTAwLCJob3N0IjoiTEFQVE9QLVI0VVZVRTM2IiwiaWQiOiJhLTFmMmUzZDRjIiwibm9uY2UiOiIwMDExMjIzMzQ0NTU2Njc3" +
            "ODg5OWFhYmJjY2RkZWVmZiIsInJlYXNvbiI6IiIsInRhc2siOm51bGwsInRpbWVvdXQiOjYwMCwidiI6MX0="
    )
    private val pcAwkward = utf8(
        "eyJhc2tlZF9ieSI6ImRldmljZTpwaG9uZSIsImNvbW1hbmQiOiJXcml0ZS1PdXRwdXQgXCJxdW90ZSBcXFwiIGFuZCAnc2luZ2xlJ1wiXG5HZXQt" +
            "SXRlbSAnQzpcXFByb2dyYW0gRmlsZXNcXHgnIHwgJSB7ICRfLk5hbWUgfVx0IyB0YWIsIHVuaWNvZGU6IGNhZsOpIOKckyDwn5SSIiwiY3dk" +
            "IjoiIiwiZXhwIjoxNzk1MDk5OTk5LCJob3N0IjoiTEFQVE9QLVI0VVZVRTM2IiwiaWQiOiJhLTBhMGIwYzBkIiwibm9uY2UiOiJmZmVlZGRj" +
            "Y2JiYWE5OTg4Nzc2NjU1NDQzMzIyMTEwMCIsInJlYXNvbiI6Ik5lZWRzIGFkbWluOiDigJxkcml2ZXLigJ0gaW5zdGFsbCAvIHRlc3QgPGI+" +
            "JmFtcDsiLCJ0YXNrIjoidC1hYmMxMjMiLCJ0aW1lb3V0IjozNjAwLCJ2IjoxfQ=="
    )
    private val pcAwkwardCommand = utf8(
        "V3JpdGUtT3V0cHV0ICJxdW90ZSBcIiBhbmQgJ3NpbmdsZSciCkdldC1JdGVtICdDOlxQcm9ncmFtIEZpbGVzXHgnIHwgJSB7ICRfLk5hbWUgfQkj" +
            "IHRhYiwgdW5pY29kZTogY2Fmw6kg4pyTIPCflJI="
    )

    @Test
    fun thePcsFirstReferenceTextIsReadAndShown() {
        // No task and an empty reason.
        assertEquals(227, pcPlain.length)
        val r = AdminRequest.parse(pcPlain)!!
        assertEquals("a-1f2e3d4c", r.id)
        assertEquals("Restart-Service Spooler", r.command)
        assertEquals("LAPTOP-R4UVUE36", r.host)
        assertEquals("D:\\salavage\\x", r.cwd)
        assertEquals("", r.reason)
        assertEquals("local", r.askedBy)
        assertNull(r.task)
        assertEquals(1795013900L, r.exp)
        assertTrue(pcPlain.toByteArray(Charsets.UTF_8).contentEquals(r.signed.toByteArray(Charsets.UTF_8)))
        assertEquals(r.command, AdminRequest.reveal(r.command))
        assertEquals(0, AdminRequest.concealedCount(r.command))
    }

    @Test
    fun thePcsSecondReferenceTextIsReadAndShown() {
        // Quotes, backslashes, a line end, a tab, and letters written as themselves, one outside the basic plane.
        assertEquals(363, pcAwkward.codePointCount(0, pcAwkward.length))
        val r = AdminRequest.parse(pcAwkward)!!
        assertEquals("a-0a0b0c0d", r.id)
        assertEquals(pcAwkwardCommand, r.command)
        assertTrue(r.command.startsWith("Write-Output \"quote \\\" and 'single'\"\nGet-Item 'C:\\Program Files\\x' | % { \$_.Name }\t# tab"))
        assertTrue(r.command.endsWith("caf\u00E9 \u2713 " + String(Character.toChars(0x1F512))))
        assertEquals("LAPTOP-R4UVUE36", r.host)
        assertEquals("", r.cwd)
        assertEquals("Needs admin: \u201Cdriver\u201D install / test <b>&amp;", r.reason)
        assertEquals("device:phone", r.askedBy)
        assertEquals("t-abc123", r.task)
        assertEquals(1795099999L, r.exp)
        assertTrue(pcAwkward.toByteArray(Charsets.UTF_8).contentEquals(r.signed.toByteArray(Charsets.UTF_8)))
        // What is put on screen is the command itself: its line end and tab stay, and nothing in it needs writing out.
        assertEquals(r.command, AdminRequest.reveal(r.command))
        assertEquals(0, AdminRequest.concealedCount(r.command))
        assertEquals(r.reason, AdminRequest.reveal(r.reason))
    }

    @Test
    fun partsThatMayBeLeftOutAreEmpty() {
        val r = AdminRequest.parse("""{"command":"whoami","exp":1795013900,"host":"PC","id":"a-00000000","v":1}""")!!
        assertEquals("", r.cwd)
        assertEquals("", r.reason)
        assertEquals("", r.askedBy)
        assertNull(r.task)
    }

    // ------------------------------------------------------------------ what is refused

    @Test
    fun onlyVersionOneIsAccepted() {
        assertNull(AdminRequest.parse(with(""""v":1}""", """"v":2}""")))
        assertNull(AdminRequest.parse(with(""""v":1}""", """"v":"1"}""")))
        assertNull(AdminRequest.parse(with(""""v":1}""", """"v":true}""")))
        assertNull(AdminRequest.parse(with(""","v":1}""", "}")))
    }

    @Test
    fun aRequestWithoutAnIdACommandAPcOrAnExpiryIsRefused() {
        assertNull(AdminRequest.parse(with(""""id":"a-1f2e3d4c",""", "")))
        assertNull(AdminRequest.parse(with("a-1f2e3d4c", "a-1F2E3D4C")))
        assertNull(AdminRequest.parse(with("a-1f2e3d4c", "t-1f2e3d4c")))
        assertNull(AdminRequest.parse(with("a-1f2e3d4c", "a-1f2e3d4c0")))
        assertNull(AdminRequest.parse(with(""""command":"Restart-Service Spooler",""", "")))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "   ")))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "a\\u0000b")))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "x".repeat(AdminRequest.MAX_COMMAND + 1))))
        assertNull(AdminRequest.parse(with(""""host":"LAPTOP-R4UVUE36",""", "")))
        assertNull(AdminRequest.parse(with("LAPTOP-R4UVUE36", " ")))
        assertNull(AdminRequest.parse(with(""""exp":1795013900,""", "")))
        assertNull(AdminRequest.parse(with(""""exp":1795013900""", """"exp":"1795013900"""")))
        assertNull(AdminRequest.parse(with(""""exp":1795013900""", """"exp":0""")))
        assertNull(AdminRequest.parse(with(""""exp":1795013900""", """"exp":1795013900.5""")))
    }

    @Test
    fun partsOfTheWrongKindAreRefused() {
        assertNull(AdminRequest.parse(with(""""cwd":"D:\\x"""", """"cwd":null""")))
        assertNull(AdminRequest.parse(with(""""reason":"the print queue is stuck"""", """"reason":7""")))
        assertNull(AdminRequest.parse(with(""""asked_by":"local"""", """"asked_by":false""")))
        assertNull(AdminRequest.parse(with(""""task":"t-abc123"""", """"task":12""")))
        assertNull(AdminRequest.parse(with(""""task":"t-abc123"""", """"task":["t-abc123"]""")))
        assertNull(AdminRequest.parse(with(""""task":"t-abc123"""", """"task":{"id":"t-abc123"}""")))
    }

    @Test
    fun aTextThatCouldBeReadTwoWaysIsRefused() {
        // The command named twice: one reader would show the first and another would run the second.
        assertNull(AdminRequest.parse(with(""""cwd":""", """"command":"Remove-Item C:\\ -Recurse","cwd":""")))
        assertNull(AdminRequest.parse(with(""""v":1}""", """"v":1,"command":"Remove-Item C:\\ -Recurse"}""")))
        // The same request written another way: spaces, another key order, other escapes, a number written oddly.
        assertNull(AdminRequest.parse(with(""","cwd"""", """, "cwd"""")))
        assertNull(AdminRequest.parse(with("""":"local"""", """": "local"""")))
        assertNull(AdminRequest.parse(" $plain"))
        assertNull(AdminRequest.parse("$plain\n"))
        assertNull(AdminRequest.parse(with("""{"asked_by":"local",""", "{").replace(""""v":1}""", """"v":1,"asked_by":"local"}""")))
        assertNull(AdminRequest.parse(with("Restart-Service", "Restart\\u002dService")))
        assertNull(AdminRequest.parse(with("Restart-Service", "Restart\\/Service")))
        assertNull(AdminRequest.parse(with(""""timeout":600""", """"timeout":0600""")))
        assertNull(AdminRequest.parse(with(""""timeout":600""", """"timeout":-0""")))
        assertNull(AdminRequest.parse(with(""""timeout":600""", """"timeout":6e2""")))
        // A line end inside text has to be written as \n, never as the character itself.
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service\nSpooler")))
        assertNotNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service\\nSpooler")))
    }

    @Test
    fun whatIsNotARequestAtAllIsRefused() {
        assertNull(AdminRequest.parse(null))
        assertNull(AdminRequest.parse(""))
        assertNull(AdminRequest.parse("{}"))
        assertNull(AdminRequest.parse("[]"))
        assertNull(AdminRequest.parse("null"))
        assertNull(AdminRequest.parse(plain.dropLast(1)))
        assertNull(AdminRequest.parse(plain + plain))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service \\")))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service \\u12")))
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service \\x41")))
        // Half of a character pair cannot be written as UTF-8, so what was signed would not be what was shown.
        assertNull(AdminRequest.parse(with("Restart-Service Spooler", "Restart-Service \uD83D")))
        assertNull(AdminRequest.parse(with("the print queue is stuck", "x".repeat(AdminRequest.MAX_SIGNED))))
    }

    @Test
    fun theSignedTextIsHandedBackUntouched() {
        // What goes to the Keystore is r.signed as UTF-8: the very bytes that arrived.
        val r = AdminRequest.parse(awkward)!!
        assertTrue(awkward.toByteArray(Charsets.UTF_8).contentEquals(r.signed.toByteArray(Charsets.UTF_8)))
    }

    @Test
    fun aRequestIdIsAAndEightHexDigits() {
        assertTrue(AdminRequest.isId("a-1f2e3d4c"))
        assertTrue(AdminRequest.isId("a-00000000"))
        assertFalse(AdminRequest.isId(null))
        assertFalse(AdminRequest.isId(""))
        assertFalse(AdminRequest.isId("a-1f2e3d4"))
        assertFalse(AdminRequest.isId("a-1f2e3d4c5"))
        assertFalse(AdminRequest.isId("a-1F2E3D4C"))
        assertFalse(AdminRequest.isId("a-1f2e3d4g"))
        assertFalse(AdminRequest.isId("a-1f2e3d4c&wait=25"))
        assertFalse(AdminRequest.isId("a-1f2e3d4c\n"))
        assertFalse(AdminRequest.isId("t-1f2e3d4c"))
    }

    // ------------------------------------------------------------------ expiry

    @Test
    fun secondsLeftCountDownToTheExpiryAndStopAtNone() {
        val exp = 1795013900L
        assertEquals(300, AdminRequest.secondsLeft(exp, (exp - 300) * 1000))
        assertEquals(1, AdminRequest.secondsLeft(exp, exp * 1000 - 1))
        assertEquals(1, AdminRequest.secondsLeft(exp, exp * 1000 - 1000))
        assertEquals(0, AdminRequest.secondsLeft(exp, exp * 1000))
        assertEquals(0, AdminRequest.secondsLeft(exp, exp * 1000 + 60_000))
        assertFalse(AdminRequest.expired(exp, exp * 1000 - 1))
        assertTrue(AdminRequest.expired(exp, exp * 1000))
        assertTrue(AdminRequest.expired(exp, exp * 1000 + 1))
    }

    @Test
    fun theCountdownReadsAsMinutesAndSeconds() {
        assertEquals("5:00", AdminRequest.countdown(300))
        assertEquals("4:32", AdminRequest.countdown(272))
        assertEquals("0:09", AdminRequest.countdown(9))
        assertEquals("0:00", AdminRequest.countdown(0))
        assertEquals("0:00", AdminRequest.countdown(-5))
        assertEquals("15:00", AdminRequest.countdown(900))
    }

    @Test
    fun theCountdownRunsOnThePcsClock() {
        // The PC is 90 seconds ahead of the phone: on the phone's own clock the request would look good for longer.
        val exp = 1795013900L
        val phoneNow = (exp - 200) * 1000
        val offset = AdminRequest.clockOffsetMs(phoneNow + 90_000, phoneNow)
        assertEquals(90_000, offset)
        assertEquals(110, AdminRequest.secondsLeft(exp, phoneNow + offset))
        // No Date on the reply: the phone's clock is all there is.
        assertEquals(0, AdminRequest.clockOffsetMs(0, phoneNow))
    }

    // ------------------------------------------------------------------ showing text from the PC

    @Test
    fun charactersThatHideOrReorderAreWrittenOut() {
        assertEquals("dir C:\\ /s", AdminRequest.reveal("dir C:\\ /s"))
        assertEquals("one\ntwo\n\tthree", AdminRequest.reveal("one\r\ntwo\n\tthree"))
        assertEquals("a<U+000D>b", AdminRequest.reveal("a\rb"))
        assertEquals("a<U+202E>b<U+200B>c<U+0001><U+007F>", AdminRequest.reveal("a\u202Eb\u200Bc\u0001\u007F"))
        assertEquals("a<U+2028>b", AdminRequest.reveal("a\u2028b"))
        assertEquals("<U+E0041>", AdminRequest.reveal(String(Character.toChars(0xE0041))))
        // Letters of every script, and characters outside the basic plane, are left as they are.
        val letters = "h\u00E9llo \u65E5\u672C " + String(Character.toChars(0x1F600))
        assertEquals(letters, AdminRequest.reveal(letters))
        assertEquals(0, AdminRequest.concealedCount("one\r\ntwo\n\tthree"))
        assertEquals(4, AdminRequest.concealedCount("a\u202Eb\u200Bc\u0001\u007F"))
        assertEquals(1, AdminRequest.concealedCount("a\rb"))
    }

    @Test
    fun longOutputKeepsItsEndAndSaysSo() {
        val short = AdminRequest.tail("all of it", 100)
        assertEquals("all of it", short.text)
        assertFalse(short.cut)
        val long = AdminRequest.tail("0123456789", 4)
        assertEquals("6789", long.text)
        assertEquals(10, long.total)
        assertTrue(long.cut)
        // The cut never lands inside a character pair.
        val face = String(Character.toChars(0x1F600))
        assertEquals("b", AdminRequest.tail("a" + face + "b", 2).text)
    }

    // ------------------------------------------------------------------ the key's number

    @Test
    fun theKeysNumberMatchesTheContractsExample() {
        val spki = Base64.getDecoder().decode(
            "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEE5myq/GbH1Ob/0lWAtNe/auaCeBCaOv6vDyIrf1vTaOk6Mw6633VaeUCew1g3sN+IzrRzPUf6/R3Pk6sVgUjiw=="
        )
        assertEquals("0529-3889-4750-6556", AdminRequest.code(spki))
    }

    @Test
    fun theKeysNumberIsAlwaysSixteenDigitsInFourGroups() {
        val seen = HashSet<String>()
        var pastTheSignBit = 0
        for (seed in 0 until 400) {
            val spki = ByteArray(91) { i -> if (i == 0) seed.toByte() else if (i == 1) (seed shr 8).toByte() else (i * 31).toByte() }
            val code = AdminRequest.code(spki)
            assertTrue(code, Regex("""\d{4}-\d{4}-\d{4}-\d{4}""").matches(code))
            seen.add(code)
            // Checked against arithmetic that has no sign to get wrong.
            val hash = java.security.MessageDigest.getInstance("SHA-256").digest(spki)
            val exact = java.math.BigInteger(1, hash.copyOf(8)).mod(java.math.BigInteger.TEN.pow(16))
            assertEquals(exact.toString().padStart(16, '0'), code.replace("-", ""))
            if (hash[0] < 0) pastTheSignBit++
        }
        assertEquals(400, seen.size)
        // About half of all keys have a first byte of 0x80 or more, where a signed remainder would go wrong.
        assertTrue(pastTheSignBit > 100)
    }

    @Test
    fun theKeysNumberIsSetAsTwoLinesOfTwoGroups() {
        assertEquals("0529-3889\n4750-6556", AdminRequest.codeLines("0529-3889-4750-6556"))
        // Nothing but a number of four groups is rearranged.
        assertEquals("4750-6556", AdminRequest.codeLines("4750-6556"))
        assertEquals("", AdminRequest.codeLines(""))
    }

    @Test
    fun aKeyIsEnrolledWhenThePcListsItsNumber() {
        val mine = "0529-3889-4750-6556"
        val state = JSONObject(
            """{"ready":true,"keys":[{"name":"tablet","code":"1111-2222-3333-4444","added":1.5},
            {"name":"phone","code":"0529-3889-4750-6556"}],
            "pending_key":{"name":"phone","code":"9999-0000-9999-0000","at":2.5},"waiting":[]}"""
        )
        assertTrue(AdminRequest.enrolled(state, mine))
        assertFalse(AdminRequest.enrolled(state, "0529-3889-4750-6557"))
        // The old short number of the same key is not this key's number.
        assertFalse(AdminRequest.enrolled(state, "4750-6556"))
        assertFalse(AdminRequest.enrolled(JSONObject("""{"keys":[{"name":"phone","code":"4750-6556"}]}"""), mine))
        assertEquals("9999-0000-9999-0000", AdminRequest.pendingCode(state))
        val none = JSONObject("""{"keys":[],"pending_key":null}""")
        assertFalse(AdminRequest.enrolled(none, mine))
        assertNull(AdminRequest.pendingCode(none))
        assertFalse(AdminRequest.enrolled(null, mine))
        assertFalse(AdminRequest.enrolled(JSONObject("""{"keys":3}"""), mine))
        assertNull(AdminRequest.pendingCode(null))
    }

    // ------------------------------------------------------------------ the watcher

    @Test
    fun waitingRequestsAreReadFromTheState() {
        val state = JSONObject("""{"elevate":{"ready":true,"helper":true,"keys":1,"waiting":["a-1f2e3d4c","a-00000001"],"pending_key":false}}""")
        assertEquals(setOf("a-1f2e3d4c", "a-00000001"), AdminRequest.waiting(state))
        assertEquals(emptySet<String>(), AdminRequest.waiting(JSONObject("""{"elevate":{"waiting":[]}}""")))
        assertEquals(emptySet<String>(), AdminRequest.waiting(JSONObject("""{"elevate":{"ready":false}}""")))
    }

    @Test
    fun idsThatAreNotRequestIdsAreLeftOut() {
        val state = JSONObject("""{"elevate":{"waiting":["a-1f2e3d4c","../x","a-1f2e3d4c&x=1",7,null,"t-000001"]}}""")
        assertEquals(setOf("a-1f2e3d4c"), AdminRequest.waiting(state))
    }

    @Test
    fun anOlderPcSaysNothingAboutAdminRequests() {
        assertNull(AdminRequest.waiting(JSONObject("""{"dispatch":{"tasks":[]}}""")))
        assertNull(AdminRequest.waiting(JSONObject("""{"elevate":null}""")))
        assertNull(AdminRequest.waiting(null))
    }
}
