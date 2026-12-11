package com.cyberdeck.dispatch

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File

/** What the app accepts as an update from the PC, and what it refuses (Update.kt). */
class UpdateTest {
    private val sha = "ab".repeat(32)
    private val signer = setOf("11".repeat(32))

    private fun offerJson() = JSONObject().put("code", 9).put("name", "1.8").put("size", 6_500_000).put("sha256", sha)
        .put("notes", "Updates itself from the PC").put("published", 1795600000.5)

    private fun offer() = Update.offer(offerJson())!!

    @Test
    fun readsWhatThePcOffers() {
        val o = offer()
        assertEquals(9L, o.code)
        assertEquals("1.8", o.name)
        assertEquals(6_500_000L, o.size)
        assertEquals(sha, o.sha256)
        assertEquals("Updates itself from the PC", o.notes)
    }

    @Test
    fun nothingOnOfferIsNull() {
        assertNull(Update.offer(null))
        assertNull(Update.offer(JSONObject().put("code", 0)))
        assertNull(Update.offer(JSONObject("""{"error":"not found"}""")))
    }

    @Test
    fun anOfferTheAppWillNotActOnIsNull() {
        assertNull(Update.offer(offerJson().put("sha256", "abc")))                      // not a SHA-256
        assertNull(Update.offer(offerJson().put("sha256", "zz".repeat(32))))
        assertNull(Update.offer(offerJson().put("size", 0)))
        assertNull(Update.offer(offerJson().put("size", Update.MAX_BYTES + 1)))         // larger than the app will fetch
        assertNull(Update.offer(offerJson().put("code", -3)))
        assertNotNull(Update.offer(offerJson().put("sha256", sha.uppercase())))          // case does not matter
    }

    @Test
    fun aLongNameOrNoteIsCutAndAMissingNameIsTheCode() {
        assertEquals(40, Update.offer(offerJson().put("name", "v".repeat(300)))!!.name.length)
        assertEquals(600, Update.offer(offerJson().put("notes", "n".repeat(5000)))!!.notes.length)
        assertEquals("9", Update.offer(offerJson().put("name", ""))!!.name)
        assertEquals("", Update.offer(offerJson().put("notes", JSONObject.NULL))!!.notes)
    }

    @Test
    fun theVersionOnOfferIsReadFromTheStateTheWatcherAlreadyAsksFor() {
        val state = JSONObject("""{"dispatch":{},"appupdate":{"code":9,"name":"1.8"}}""")
        assertEquals(9L, Update.offeredCode(state))
        assertEquals("1.8", Update.offeredName(state))
        assertEquals(0L, Update.offeredCode(JSONObject("""{"dispatch":{}}""")))        // an older manager
        assertEquals("", Update.offeredName(JSONObject("""{"dispatch":{}}""")))
        assertEquals(0L, Update.offeredCode(null))
        assertEquals(0L, Update.offeredCode(JSONObject("""{"appupdate":{"code":-4}}""")))
        assertEquals(0L, Update.offeredCode(JSONObject("""{"appupdate":"9"}""")))
    }

    private fun judge(
        fileSha: String = sha, pkg: String? = "com.cyberdeck.dispatch", code: Long = 9, mine: Long = 8,
        theirs: Set<String>? = signer, ours: Set<String>? = signer,
    ) = Update.judge(offer(), fileSha, pkg, code, "com.cyberdeck.dispatch", mine, theirs, ours)

    @Test
    fun theFileThePcNamedNewerAndFromTheSameSignerIsTaken() {
        assertEquals(Update.Verdict.OK, judge())
        assertEquals(Update.Verdict.OK, judge(fileSha = sha.uppercase()))
    }

    @Test
    fun anotherFileIsRefused() {
        assertEquals(Update.Verdict.WRONG_FILE, judge(fileSha = "cd".repeat(32)))
        assertEquals(Update.Verdict.WRONG_FILE, judge(code = 10))        // the right hash cannot carry another version
    }

    @Test
    fun anotherAppIsRefused() {
        assertEquals(Update.Verdict.NOT_THIS_APP, judge(pkg = "com.example.other"))
        assertEquals(Update.Verdict.UNREADABLE, judge(pkg = null))
    }

    @Test
    fun theSameOrAnOlderVersionIsRefused() {
        assertEquals(Update.Verdict.NOT_NEWER, judge(mine = 9))
        assertEquals(Update.Verdict.NOT_NEWER, judge(mine = 12))
        assertEquals(Update.Verdict.NOT_NEWER, judge(mine = Long.MAX_VALUE))    // what is installed could not be read
    }

    @Test
    fun anotherSignerIsRefused() {
        assertEquals(Update.Verdict.OTHER_SIGNER, judge(theirs = setOf("22".repeat(32))))
        assertEquals(Update.Verdict.OTHER_SIGNER, judge(theirs = signer + "22".repeat(32)))
    }

    @Test
    fun signersAndroidWillNotNameAreLeftToItsInstaller() {
        assertEquals(Update.Verdict.OK, judge(theirs = null))
        assertEquals(Update.Verdict.OK, judge(ours = null))
    }

    @Test
    fun hashesAFile() {
        val f = File.createTempFile("update", ".bin")
        try {
            f.writeText("abc")
            assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", Update.sha256(f))
        } finally {
            f.delete()
        }
        assertEquals("00ff10", Update.hex(byteArrayOf(0, -1, 16)))
        assertEquals("6.5 MB", Update.megabytes(6_539_818).replace(',', '.'))
    }
}
