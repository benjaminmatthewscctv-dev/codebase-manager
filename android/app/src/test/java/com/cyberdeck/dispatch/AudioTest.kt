package com.cyberdeck.dispatch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Random
import kotlin.math.PI
import kotlin.math.sin

/** The arithmetic behind CBMNative.listen and speak: loudness, the WAV file, when speech starts and ends. */
class AudioTest {
    private val frameMs = Pcm.FRAME_MS

    /** Feed the same loudness for a while. -> the first reason to stop, and when (ms), or null. */
    private fun Vad.hold(db: Float, ms: Int): Pair<Vad.End, Int>? {
        repeat(ms / frameMs) {
            feed(db)?.let { return it to elapsedMs }
        }
        return null
    }

    // ---- options

    @Test
    fun optionsAsTheContractWritesThem() {
        val o = ListenOptions.parse("""{"auto_stop": false, "silence_ms": 900, "max_s": 45}""")
        assertFalse(o.autoStop)
        assertEquals(900, o.silenceMs)
        assertEquals(45, o.maxSeconds)
    }

    @Test
    fun missingOrBrokenOptionsFallBackToTheDefaults() {
        for (text in listOf(null, "", "{}", "not json", "[1,2]", """{"silence_ms": "soon"}""")) {
            val o = ListenOptions.parse(text)
            assertTrue(o.autoStop)
            assertEquals(1300, o.silenceMs)
            assertEquals(30, o.maxSeconds)
        }
    }

    @Test
    fun optionsAreKeptWithinLimits() {
        val long = ListenOptions.parse("""{"silence_ms": 9999999, "max_s": 86400}""")
        assertEquals(10000, long.silenceMs)
        assertEquals(120, long.maxSeconds)          // the PC refuses anything longer
        val short = ListenOptions.parse("""{"silence_ms": -5, "max_s": 0}""")
        assertEquals(300, short.silenceMs)
        assertEquals(1, short.maxSeconds)
    }

    // ---- loudness

    @Test
    fun loudnessInDecibels() {
        assertEquals(Pcm.SILENT_DB, Pcm.db(ShortArray(Pcm.FRAME)), 0.001f)
        assertEquals(Pcm.SILENT_DB, Pcm.db(ShortArray(0)), 0.001f)
        // A full-scale square wave is 0 dB; a tenth of that is 20 dB down.
        assertEquals(0f, Pcm.db(ShortArray(Pcm.FRAME) { if (it % 2 == 0) 32767 else -32768 }), 0.01f)
        assertEquals(-20f, Pcm.db(ShortArray(Pcm.FRAME) { if (it % 2 == 0) 3277 else -3277 }), 0.01f)
        // A full-scale sine is 3 dB down.
        val sine = ShortArray(Pcm.FRAME) { (32767 * sin(2 * PI * it / 32)).toInt().toShort() }
        assertEquals(-3.01f, Pcm.db(sine), 0.05f)
        // Only the first count samples are measured.
        val half = ShortArray(Pcm.FRAME) { if (it < 160) 0 else 20000 }
        assertEquals(Pcm.SILENT_DB, Pcm.db(half, 160), 0.001f)
    }

    @Test
    fun theMeterReadsNothingInAQuietRoomAndMidScaleForSpeech() {
        assertEquals(0f, Pcm.level(Pcm.SILENT_DB), 0f)
        assertEquals(0f, Pcm.level(-70f), 0f)
        assertEquals(1f, Pcm.level(0f), 0f)
        assertEquals(1f, Pcm.level(-15f), 0.0001f)
        // Ordinary speech, on a quietly set microphone and on a hot one, sits between 0.3 and 0.8.
        for (db in listOf(-50f, -45f, -35f, -25f)) {
            assertTrue("level at $db dB", Pcm.level(db) in 0.3f..0.8f)
        }
        assertTrue(Pcm.level(-40f) > Pcm.level(-50f))
    }

    // ---- the WAV file

    @Test
    fun wavHeaderAndSamples() {
        val samples = shortArrayOf(0, 1, -1, 32767, -32768, 258)
        val wav = Pcm.wav(samples)
        assertEquals(44 + 12, wav.size)
        val b = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals("RIFF", String(wav, 0, 4, Charsets.US_ASCII))
        assertEquals(36 + 12, b.getInt(4))
        assertEquals("WAVE", String(wav, 8, 4, Charsets.US_ASCII))
        assertEquals("fmt ", String(wav, 12, 4, Charsets.US_ASCII))
        assertEquals(16, b.getInt(16))
        assertEquals(1, b.getShort(20).toInt())         // PCM
        assertEquals(1, b.getShort(22).toInt())         // mono
        assertEquals(16000, b.getInt(24))
        assertEquals(32000, b.getInt(28))               // bytes a second
        assertEquals(2, b.getShort(32).toInt())         // bytes a sample
        assertEquals(16, b.getShort(34).toInt())        // bits a sample
        assertEquals("data", String(wav, 36, 4, Charsets.US_ASCII))
        assertEquals(12, b.getInt(40))
        for ((i, s) in samples.withIndex()) assertEquals(s, b.getShort(44 + 2 * i))
        // 258 = 0x0102: the low byte comes first.
        assertEquals(2, wav[54].toInt())
        assertEquals(1, wav[55].toInt())
    }

    @Test
    fun wavKeepsOnlyTheSamplesThatWereRecorded() {
        val buffer = ShortArray(1000) { 7 }
        val wav = Pcm.wav(buffer, 10)
        assertEquals(44 + 20, wav.size)
        assertEquals(20, ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN).getInt(40))
        assertEquals(44, Pcm.wav(buffer, 0).size)
        assertEquals(44 + 2000, Pcm.wav(buffer, 5000).size)     // never past the end of the buffer
    }

    @Test
    fun javaReadsTheWavBack() {
        // A second opinion on the header from Java's own WAV reader. It is part of the JDK the tests run on but not of
        // Android, so the tests cannot name its classes and reach it by reflection.
        val samples = ShortArray(1600) { (it * 20 - 16000).toShort() }
        val reader = Class.forName("javax.sound.sampled.AudioSystem")
        val stream = reader.getMethod("getAudioInputStream", java.io.InputStream::class.java)
            .invoke(null, Pcm.wav(samples).inputStream())!!
        fun read(target: Any, getter: String): Any = target.javaClass.getMethod(getter).invoke(target)!!
        val format = read(stream, "getFormat")
        assertEquals(16000f, read(format, "getSampleRate"))
        assertEquals(1, read(format, "getChannels"))
        assertEquals(16, read(format, "getSampleSizeInBits"))
        assertEquals(false, read(format, "isBigEndian"))
        assertEquals("PCM_SIGNED", read(format, "getEncoding").toString())
        assertEquals(1600L, read(stream, "getFrameLength"))
    }

    // ---- when speech starts and ends

    @Test
    fun speechThenSilenceStopsTheRecording() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        assertNull(vad.hold(-70f, 1000))
        assertFalse(vad.speech)
        assertNull(vad.hold(-40f, 1000))
        assertTrue(vad.speech)
        val (end, at) = vad.hold(-70f, 5000)!!
        assertEquals(Vad.End.SILENCE, end)
        // 2 s in when the speaker stopped, then 1.3 s of silence, give or take the tenth of a second it takes to be sure.
        assertTrue("stopped at $at ms", at in 3300..3500)
    }

    @Test
    fun speechIsNoticedWithinAFifthOfASecond() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        vad.hold(-65f, 2000)
        var heardAt = -1
        repeat(50) {
            vad.feed(-38f)
            if (vad.speech && heardAt < 0) heardAt = vad.elapsedMs
        }
        assertTrue("heard at $heardAt ms", heardAt in 2060..2200)
    }

    @Test
    fun aPauseShorterThanTheLimitDoesNotStopIt() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        vad.hold(-70f, 600)
        assertNull(vad.hold(-40f, 800))
        assertNull(vad.hold(-70f, 1000))        // thinking
        assertNull(vad.hold(-40f, 800))
        val (end, at) = vad.hold(-70f, 5000)!!
        assertEquals(Vad.End.SILENCE, end)
        assertTrue("stopped at $at ms", at in 4500..4700)
    }

    @Test
    fun nobodySpeakingGivesUpAfterEightSeconds() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        val (end, at) = vad.hold(-68f, 20000)!!
        assertEquals(Vad.End.NO_SPEECH, end)
        assertEquals(Vad.NO_SPEECH_MS, at)
        assertFalse(vad.speech)
    }

    @Test
    fun aShortRecordingWithNoSpeechEndsAsNoSpeechNotAsFull() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 3000)
        val (end, at) = vad.hold(-68f, 20000)!!
        assertEquals(Vad.End.NO_SPEECH, end)
        assertEquals(3000, at)
    }

    @Test
    fun talkingWithoutAPauseStopsAtTheLongestLength() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 6000)
        vad.hold(-70f, 500)
        // Speech with the short dips there are between words.
        var end: Pair<Vad.End, Int>? = null
        while (end == null) end = vad.hold(-38f, 300) ?: vad.hold(-62f, 60)
        assertEquals(Vad.End.FULL, end.first)
        assertEquals(6000, end.second)
    }

    @Test
    fun withoutAutoStopSilenceDoesNotEndIt() {
        val vad = Vad(autoStop = false, silenceMs = 1300, maxMs = 10000)
        vad.hold(-70f, 500)
        assertNull(vad.hold(-40f, 1000))
        val (end, at) = vad.hold(-70f, 20000)!!
        assertEquals(Vad.End.FULL, end)
        assertEquals(10000, at)
        assertTrue(vad.speech)
    }

    @Test
    fun aClickIsNotSpeech() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        vad.hold(-70f, 1000)
        repeat(5) {
            vad.hold(-20f, 40)      // two loud frames
            vad.hold(-70f, 700)
        }
        assertFalse(vad.speech)
    }

    @Test
    fun aNoisyRoomIsNotSpeechButAVoiceOverItIs() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        val noise = Random(7)
        repeat(150) { vad.feed(-45f + noise.nextFloat() * 4f) }       // 3 s of steady noise, wandering by 4 dB
        assertFalse(vad.speech)
        assertEquals(-45f, vad.floorDb, 2f)
        repeat(50) { vad.feed(-30f + noise.nextFloat() * 4f) }
        assertTrue(vad.speech)
        var end: Vad.End? = null
        var n = 0
        while (end == null && n++ < 500) end = vad.feed(-45f + noise.nextFloat() * 4f)
        assertEquals(Vad.End.SILENCE, end)
    }

    @Test
    fun speakingBeforeTheMicrophoneOpensIsStillHeard() {
        // The first thing the microphone hears is the voice, so the room's level is not known until the first pause.
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        assertNull(vad.hold(-40f, 1000))
        val (end, at) = vad.hold(-70f, 5000)!!
        assertTrue(vad.speech)
        assertEquals(Vad.End.SILENCE, end)
        assertTrue("stopped at $at ms", at in 2300..2500)
    }

    @Test
    fun theZerosAMicrophoneStartsWithDoNotCountAsTheRoom() {
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        vad.hold(Pcm.SILENT_DB, 300)
        assertTrue(vad.floorDb.isInfinite())        // nothing heard yet
        vad.hold(-58f, 3000)                        // an ordinary room: not speech, though far above zeros
        assertFalse(vad.speech)
        assertEquals(-58f, vad.floorDb, 0.5f)
    }

    @Test
    fun realSamplesGoThroughTheWholeChain() {
        // Hiss, then a 200 Hz tone standing in for a voice, then hiss again; measured from samples, not decibels.
        val random = Random(3)
        fun hiss() = ShortArray(Pcm.FRAME) { (random.nextGaussian() * 30).toInt().toShort() }
        var phase = 0
        fun tone() = ShortArray(Pcm.FRAME) { (1500 * sin(2 * PI * 200 * (phase++) / Pcm.RATE)).toInt().toShort() }
        val vad = Vad(autoStop = true, silenceMs = 1300, maxMs = 30000)
        repeat(50) { assertNull(vad.feed(Pcm.db(hiss()))) }
        assertFalse(vad.speech)
        repeat(40) { assertNull(vad.feed(Pcm.db(tone()))) }
        assertTrue(vad.speech)
        var end: Vad.End? = null
        var frames = 0
        while (end == null && frames++ < 500) end = vad.feed(Pcm.db(hiss()))
        assertEquals(Vad.End.SILENCE, end)
        assertTrue("frames of silence: $frames", frames in 65..75)
    }

    // ---- text for the phone's voice

    @Test
    fun shortTextIsOnePiece() {
        assertEquals(listOf("Two tasks are waiting."), speechChunks("  Two tasks are waiting.  ", 100))
        assertEquals(emptyList<String>(), speechChunks("   ", 100))
    }

    @Test
    fun longTextIsCutAtSentenceEnds() {
        val text = "The build passed. Three tests were skipped! Do you want the list? It is short."
        val pieces = speechChunks(text, 50)
        assertEquals(listOf("The build passed. Three tests were skipped!", "Do you want the list? It is short."), pieces)
        assertTrue(pieces.all { it.length <= 50 })
    }

    @Test
    fun textWithoutSentencesIsCutBetweenWordsOrAsALastResortAnywhere() {
        val words = speechChunks("alpha beta gamma delta epsilon zeta", 12)
        assertTrue(words.all { it.length <= 12 })
        assertEquals("alpha beta gamma delta epsilon zeta", words.joinToString(" "))
        val solid = speechChunks("x".repeat(25), 10)
        assertEquals(listOf(10, 10, 5), solid.map { it.length })
    }
}
