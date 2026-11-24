package com.cyberdeck.dispatch

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Process
import kotlin.math.max
import kotlin.math.min

/**
 * One recording from the phone's microphone, for the page's CBMNative.listen: 16 kHz, one channel, 16-bit, from the
 * "voice recognition" source (the microphone as it is, without the call processing that confuses recognisers).
 *
 * It runs on its own thread and is the only code that touches the microphone. [Vad] decides when speech starts and
 * when to stop; the result is a WAV file in memory, which never touches the phone's storage. The microphone is
 * released before [Listener.onEnd] is called, whatever the reason for ending.
 */
class Recorder(private val options: ListenOptions, private val listener: Listener) {

    /** Called on the recorder's own thread, in this order: onListening, then onLevel/onSpeech, then onEnd once. */
    interface Listener {
        fun onListening()
        fun onLevel(level: Float)
        fun onSpeech()
        fun onEnd(end: End)
    }

    sealed class End {
        /** Something was recorded; [wav] is the whole file. */
        class Recording(val wav: ByteArray) : End()

        /** Nobody spoke, or it was over too soon to hold a word. */
        object NoSpeech : End()

        /** The microphone could not be opened or stopped working (another app may have it). */
        object Unavailable : End()

        /** [discard] was called; nothing is kept. */
        object Discarded : End()
    }

    @Volatile private var ask = RUN
    @Volatile private var record: AudioRecord? = null
    @Volatile private var previous: Thread? = null
    private val thread = Thread({ run() }, "dispatch-recorder")

    /**
     * Begin. [after] is the recording before this one, if it may still be letting go of the microphone (the page
     * cancelled and listened again at once): this one waits for it, briefly, rather than fail to open.
     */
    fun start(after: Recorder? = null) {
        previous = after?.thread
        thread.start()
    }

    /** Stop now and keep what was recorded. */
    fun finish() {
        if (ask == RUN) ask = FINISH
    }

    /** Stop now and throw the recording away. */
    fun discard() {
        ask = DISCARD
        // The thread notices within one frame (20 ms). Stopping from here as well makes a read that is stuck return.
        try {
            record?.stop()
        } catch (e: IllegalStateException) {
            // already stopped or released: that is what was wanted
        }
    }

    // The caller (TalkBridge) starts a recorder only after RECORD_AUDIO was granted; a refusal is caught below anyway.
    @SuppressLint("MissingPermission")
    private fun run() {
        Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO)
        var end: End = End.Unavailable
        var rec: AudioRecord? = null
        try {
            previous?.join(500)
            previous = null
            val smallest = AudioRecord.getMinBufferSize(Pcm.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            if (smallest > 0) {
                // Room for half a second, so a busy moment on this thread does not drop sound.
                rec = AudioRecord(
                    MediaRecorder.AudioSource.VOICE_RECOGNITION, Pcm.RATE,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, max(smallest * 2, Pcm.RATE),
                )
                if (rec.state == AudioRecord.STATE_INITIALIZED && ask != DISCARD) {
                    record = rec
                    rec.startRecording()
                    if (rec.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                        listener.onListening()
                        end = capture(rec)
                    }
                }
            }
        } catch (e: InterruptedException) {
            end = End.Unavailable
        } catch (e: RuntimeException) {
            // SecurityException (permission withdrawn), IllegalStateException or IllegalArgumentException from the
            // audio system: all mean the microphone cannot be used right now.
            end = End.Unavailable
        } finally {
            record = null
            try {
                rec?.stop()
            } catch (e: IllegalStateException) {
                // never started
            }
            rec?.release()
        }
        listener.onEnd(if (ask == DISCARD) End.Discarded else end)
    }

    private fun capture(rec: AudioRecord): End {
        val vad = Vad(options.autoStop, options.silenceMs, options.maxSeconds * 1000)
        val most = options.maxSeconds * Pcm.RATE
        var pcm = ShortArray(min(most, Pcm.RATE * 10))
        var count = 0
        val frame = ShortArray(Pcm.FRAME)
        var loudest = Pcm.SILENT_DB
        var sinceLevel = 0

        recording@ while (count < most) {
            if (ask != RUN) break
            var got = 0
            while (got < frame.size) {
                val n = rec.read(frame, got, frame.size - got)
                if (n <= 0) {
                    // Stopped from outside (finish or discard), or the microphone failed.
                    if (ask == RUN) return End.Unavailable
                    break@recording
                }
                got += n
            }
            val keep = min(frame.size, most - count)
            if (count + keep > pcm.size) pcm = pcm.copyOf(min(most, pcm.size * 2))
            System.arraycopy(frame, 0, pcm, count, keep)
            count += keep

            val db = Pcm.db(frame)
            loudest = max(loudest, db)
            if (++sinceLevel >= LEVEL_EVERY) {
                listener.onLevel(Pcm.level(loudest))
                loudest = Pcm.SILENT_DB
                sinceLevel = 0
            }
            val spoke = vad.speech
            val stop = vad.feed(db)
            if (!spoke && vad.speech) listener.onSpeech()
            if (stop == Vad.End.NO_SPEECH) return End.NoSpeech
            if (stop != null) break
        }
        if (ask == DISCARD) return End.Discarded
        // The PC refuses anything under a quarter of a second, and no word fits in less.
        return if (count < Pcm.RATE * 3 / 10) End.NoSpeech else End.Recording(Pcm.wav(pcm, count))
    }

    private companion object {
        const val RUN = 0
        const val FINISH = 1
        const val DISCARD = 2
        const val LEVEL_EVERY = 100 / Pcm.FRAME_MS      // frames between level reports: ten a second
    }
}
