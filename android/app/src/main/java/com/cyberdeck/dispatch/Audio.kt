package com.cyberdeck.dispatch

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min

/*
 * The parts of listening and speaking that are plain arithmetic: no microphone, no Android classes. They are kept
 * apart from Recorder.kt so they can be tested on the PC (AudioTest), because nobody can test the microphone there.
 */

/** What the page asked CBMNative.listen for: {"auto_stop": true, "silence_ms": 1300, "max_s": 30}. */
class ListenOptions(val autoStop: Boolean = true, val silenceMs: Int = 1300, val maxSeconds: Int = 30) {
    companion object {
        /**
         * Anything missing or unreadable falls back to the default, and every number is kept within sane limits: the
         * page is trusted, but a slip there must not open the microphone for an hour. The PC refuses recordings over
         * 120 seconds.
         */
        fun parse(json: String?): ListenOptions {
            val o = try {
                JSONObject(json ?: "")
            } catch (e: Exception) {
                JSONObject()
            }
            return ListenOptions(
                autoStop = o.optBoolean("auto_stop", true),
                silenceMs = o.optInt("silence_ms", 1300).coerceIn(300, 10000),
                maxSeconds = o.optInt("max_s", 30).coerceIn(1, 120),
            )
        }
    }
}

/** 16 kHz, one channel, 16-bit samples: what the PC's speech recogniser takes without converting. */
object Pcm {
    const val RATE = 16000
    const val FRAME_MS = 20
    const val FRAME = RATE * FRAME_MS / 1000      // samples in one frame
    const val SILENT_DB = -90f                    // as quiet as db() ever reports

    /** How loud a frame is: its RMS in decibels below full scale (0 = as loud as 16 bits can hold). */
    fun db(samples: ShortArray, count: Int = samples.size): Float {
        if (count <= 0) return SILENT_DB
        var sum = 0.0
        for (i in 0 until count) {
            val s = samples[i].toDouble()
            sum += s * s
        }
        val mean = sum / count
        if (mean < 1e-3) return SILENT_DB
        return max(SILENT_DB, (10.0 * log10(mean / (32768.0 * 32768.0))).toFloat())
    }

    /**
     * Loudness as 0..1 for the page's meter. Decibels already follow how loudness is heard; the range -65..-15 dB
     * is chosen so that a quiet room reads 0 and ordinary speech sits around 0.3 to 0.8, on a phone whose microphone
     * is set the way Android asks (speech near -45 dB) as well as on one set hotter (speech near -25 dB).
     */
    fun level(db: Float): Float = ((db + 65f) / 50f).coerceIn(0f, 1f)

    /** A WAV file in memory: the 44-byte header, then the samples, low byte first. */
    fun wav(samples: ShortArray, count: Int = samples.size, rate: Int = RATE): ByteArray {
        val n = count.coerceIn(0, samples.size)
        val data = n * 2
        val out = ByteBuffer.allocate(44 + data).order(ByteOrder.LITTLE_ENDIAN)
        out.put("RIFF".toByteArray(Charsets.US_ASCII)).putInt(36 + data).put("WAVE".toByteArray(Charsets.US_ASCII))
        out.put("fmt ".toByteArray(Charsets.US_ASCII)).putInt(16)
        out.putShort(1)                 // plain PCM
        out.putShort(1)                 // one channel
        out.putInt(rate)
        out.putInt(rate * 2)            // bytes a second
        out.putShort(2)                 // bytes a sample
        out.putShort(16)                // bits a sample
        out.put("data".toByteArray(Charsets.US_ASCII)).putInt(data)
        out.asShortBuffer().put(samples, 0, n)
        return out.array()
    }
}

/**
 * Decides, frame by frame, whether someone is speaking and when the recording should end. It only looks at how loud
 * each frame is ([Pcm.db]) compared with the room.
 *
 * The room's level (the noise floor) is the quietest the smoothed signal has been over the last two to four seconds,
 * so it adapts to a noisy room, and comes back down by itself in the gaps between words. A frame is "loud" when it is
 * well above that floor. Speech starts after about a tenth of a second of loud frames (a click or a tap is shorter).
 * If the user was already speaking when the microphone opened, the floor starts too high; it drops at their first
 * pause, and the loud frames just before the pause then count as the start.
 *
 * Levels are relative because phones differ by 20 dB or more in how loud they record the same voice.
 */
class Vad(
    private val autoStop: Boolean,
    private val silenceMs: Int,
    private val maxMs: Int,
    private val frameMs: Int = Pcm.FRAME_MS,
    private val noSpeechMs: Int = NO_SPEECH_MS,
) {
    /** Why the recording should stop. */
    enum class End {
        /** The speaker stopped (only when auto_stop was asked for). */
        SILENCE,

        /** Nobody spoke. */
        NO_SPEECH,

        /** The recording reached its longest allowed length. */
        FULL,
    }

    /** True once speech has been heard. */
    var speech = false
        private set

    var elapsedMs = 0
        private set

    /** The room's level in dB, or +infinity before anything has been heard. */
    val floorDb: Float get() = max(min(blockMin, lastBlockMin), FLOOR_MIN_DB)

    private val startFrames = max(1, START_MS / frameMs)
    private val holdFrames = max(1, HOLD_MS / frameMs)
    private val lateStartFrames = max(1, LATE_START_MS / frameMs)
    private val recent = FloatArray(max(1, RECENT_MS / frameMs)) { Pcm.SILENT_DB }
    private var at = 0
    private var smooth = Float.NaN
    private var blockMin = Float.POSITIVE_INFINITY
    private var lastBlockMin = Float.POSITIVE_INFINITY
    private var blockMs = 0
    private var run = 0          // loud frames in a row, give or take one
    private var quietMs = 0      // how long it has been quiet since speech

    /** Take the loudness of the next frame. -> null to carry on, or why to stop. */
    fun feed(db: Float): End? {
        elapsedMs += frameMs
        // A microphone often starts with a thump or a run of zeros; neither says anything about the room.
        if (elapsedMs > SETTLE_MS) {
            if (db > Pcm.SILENT_DB + 1f) track(db)
            recent[at] = db
            at = (at + 1) % recent.size
            // Once speech has started a lower bar keeps it going, so words that trail off are not cut.
            val bar = max(floorDb + (if (speech) STAY_DB else START_DB), MIN_SPEECH_DB)
            run = if (db > bar) min(run + 1, startFrames + 1) else max(run - 1, 0)
            if (!speech) {
                if (run >= startFrames || recent.count { it > bar } >= lateStartFrames) {
                    speech = true
                    quietMs = 0
                }
            } else if (run >= holdFrames) {
                quietMs = 0
            } else {
                quietMs += frameMs
            }
        }
        return when {
            speech && autoStop && quietMs >= silenceMs -> End.SILENCE
            !speech && elapsedMs >= min(noSpeechMs, maxMs) -> End.NO_SPEECH
            elapsedMs >= maxMs -> End.FULL
            else -> null
        }
    }

    /** The floor: the lowest the smoothed level has been in this block of time or the one before it. */
    private fun track(db: Float) {
        smooth = if (smooth.isNaN()) db else smooth + SMOOTHING * (db - smooth)
        blockMin = min(blockMin, smooth)
        blockMs += frameMs
        if (blockMs >= BLOCK_MS) {
            lastBlockMin = blockMin
            blockMin = Float.POSITIVE_INFINITY
            blockMs = 0
        }
    }

    companion object {
        /** With no speech at all, give up after this long. */
        const val NO_SPEECH_MS = 8000

        private const val SETTLE_MS = 100         // ignored at the start
        private const val START_MS = 100          // this much loud sound in a row is speech
        private const val HOLD_MS = 60            // this much keeps speech going
        private const val RECENT_MS = 1500        // how far back the late start looks
        private const val LATE_START_MS = 300     // loud sound within that time that counts as a start
        private const val BLOCK_MS = 2000         // the floor looks back between one and two of these
        private const val SMOOTHING = 0.25f       // how fast the smoothed level follows the frames
        private const val START_DB = 9f           // above the floor to start speech
        private const val STAY_DB = 6f            // above the floor to keep it going
        private const val FLOOR_MIN_DB = -80f     // a silent input must not make the faintest hiss count as speech
        private const val MIN_SPEECH_DB = -60f    // nothing quieter than this is speech, however quiet the room
    }
}

/**
 * Text cut into pieces a text-to-speech engine accepts (Android's take up to about 4000 characters at a time), at the
 * end of a sentence where there is one, otherwise between words.
 */
fun speechChunks(text: String, limit: Int): List<String> {
    val size = max(1, limit)
    val out = ArrayList<String>()
    var rest = text.trim()
    while (rest.length > size) {
        val head = rest.substring(0, size)
        var cut = max(max(head.lastIndexOf(". "), head.lastIndexOf("! ")), max(head.lastIndexOf("? "), head.lastIndexOf('\n'))) + 1
        if (cut < size / 2) cut = head.lastIndexOf(' ')
        if (cut <= 0) cut = size
        out.add(rest.substring(0, cut).trim())
        rest = rest.substring(cut).trim()
    }
    if (rest.isNotEmpty()) out.add(rest)
    return out.filter { it.isNotEmpty() }
}
