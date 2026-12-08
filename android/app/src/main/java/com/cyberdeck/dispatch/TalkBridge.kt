package com.cyberdeck.dispatch

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.webkit.JavascriptInterface
import org.json.JSONObject
import java.util.concurrent.ExecutorService
import java.util.concurrent.FutureTask
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * What the PC's page sees as window.CBMNative: the phone's microphone and voice, for a spoken conversation with the
 * Dispatcher. The page is plain http, where a WebView gives a page no microphone of its own, so the app records
 * (see [Recorder]), sends the recording to the PC's own speech recogniser (POST /api/talk/hear) and hands the answer
 * back to the page. Audio goes to the paired PC and nowhere else, over whichever of its routes is in use (Link).
 *
 * The same object lets the page open the app's native screens for approving an administrator command by
 * fingerprint (adminInfo, adminPrompt, adminKey). The page can ask for the screen; it cannot approve anything.
 *
 * The page calls the methods marked @JavascriptInterface; the app answers with events through [Host.send], which
 * calls window.CBMNativeEvent on the page. How a listen() ends: exactly one of "heard", "error" or "idle".
 * How a speak() ends: "spoke", "speak_error", or "idle" when it was hushed; nothing when a newer speak() or a
 * listen() replaced it.
 *
 * WebView calls these methods on a thread of its own, and exposes them to whatever document is loaded. So every
 * method first moves to the main thread and checks there that the page on show is the paired PC's own, at an address
 * of the PC that was verified in this run of the app; for any other page it does nothing.
 */
class TalkBridge(
    private val activity: Activity,
    private val pairing: Pairing,
    private val io: ExecutorService,
    private val host: Host,
) {
    /** What the bridge needs from the screen it lives in. Every method is called on the main thread. */
    interface Host {
        /** True while the WebView's main frame shows the PC's own page, at one of its verified addresses. */
        fun onPcPage(): Boolean

        /** Deliver an event to the page (dropped when the page is not the PC's). */
        fun send(event: JSONObject)

        /** Ask Android for the microphone; the answer comes back through [onMicrophonePermission]. */
        fun askForMicrophone()

        /** The PC refused this phone's token. */
        fun unpaired()

        /** Whether a conversation is in progress, so the screen should not turn itself off in the middle of it. */
        fun keepAwake(busy: Boolean)
    }

    private val main = Handler(Looper.getMainLooper())
    @Volatile private var closed = false

    // Everything below is touched on the main thread only.
    private var visible = false                  // the app is on screen (between onStart and onStop)
    private var asking: ListenOptions? = null    // Android's permission question is up for this listen()
    private var take: Take? = null               // the recording in progress
    private var lastRecorder: Recorder? = null   // the one before it, which may still be letting go of the microphone
    private var upload: Api.Call? = null         // a recording on its way to the PC
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var waitingToSay: String? = null     // text held until the phone's voice has started up
    private var utterance = 0                    // counts speak() calls; ties the voice's reports to the latest one
    private var speaking = false

    // ------------------------------------------------------------------ what the page calls

    /**
     * -> {"app": "dispatch", "bridge": 1, "record": true, "speak": true, "offline": true}; "{}" for any page but
     * the PC's. "offline" says the app has its Offline screen (a language model on the phone) and this phone can run it.
     */
    @JavascriptInterface
    fun info(): String = if (onPcPageNow()) describe() else "{}"

    /**
     * Whether the page on show is the PC's own, for a call whose answer is wanted at once: it waits for the main
     * thread instead of posting to it.
     */
    private fun onPcPageNow(): Boolean {
        val ask = FutureTask { !closed && host.onPcPage() }
        if (Looper.myLooper() == Looper.getMainLooper()) ask.run() else main.post(ask)
        return try {
            ask.get(2, TimeUnit.SECONDS)
        } catch (e: Exception) {
            false
        }
    }

    /** Open the microphone (asking Android's permission the first time) and record until speech ends. */
    @JavascriptInterface
    fun listen(optsJson: String?) = ui {
        if (!host.onPcPage()) return@ui
        val options = ListenOptions.parse(optsJson)
        when {
            take != null -> send("listening")                     // already listening: say so again
            asking != null -> asking = options                    // the permission question is still up
            upload != null -> error("busy", R.string.talk_busy)
            !visible -> error("busy", R.string.talk_hidden)
            !hasMicrophone() -> error("busy", R.string.talk_no_microphone)
            activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED -> {
                asking = options
                host.askForMicrophone()
            }
            else -> start(options)
        }
        refreshAwake()
    }

    /** Stop recording now and send what was recorded to the PC. */
    @JavascriptInterface
    fun stop() = ui {
        if (!host.onPcPage()) return@ui
        val current = take
        if (current != null) {
            current.recorder.finish()
        } else {
            asking = null
            idleIfQuiet()
            refreshAwake()
        }
    }

    /** Stop and throw away: the recording, and a recording already on its way to the PC. */
    @JavascriptInterface
    fun cancel() = ui {
        if (!host.onPcPage()) return@ui
        discard()
        dropUpload()
        send("idle")
        refreshAwake()
    }

    /** Read text aloud with the phone's own voice (the page uses this when the PC's voice is not available). */
    @JavascriptInterface
    fun speak(text: String?) = ui {
        if (!host.onPcPage()) return@ui
        val words = text?.trim().orEmpty()
        when {
            words.isEmpty() -> send("spoke")
            take != null || asking != null -> speakError(R.string.speak_while_listening)
            !visible -> speakError(R.string.talk_hidden)
            else -> say(words)
        }
        refreshAwake()
    }

    /** Stop reading aloud. */
    @JavascriptInterface
    fun hush() = ui {
        if (!host.onPcPage()) return@ui
        stopSpeaking()
        idleIfQuiet()
        refreshAwake()
    }

    // ------------------------------------------------------------------ admin commands, approved by fingerprint

    /**
     * -> {"supported": true, "why": "", "has_key": true, "code": "1234-5678-9012-3456"}; "{}" for any other
     * page than the PC's.
     * The page only learns whether this phone could approve an admin command. Approving is never done from the page.
     */
    @JavascriptInterface
    fun adminInfo(): String {
        if (!onPcPageNow()) return "{}"
        // Reading the key's number asks the phone's secure hardware, so it is done here, on WebView's own thread.
        return try {
            AdminKey.describe(activity.applicationContext).toString()
        } catch (e: Exception) {
            "{}"
        }
    }

    /**
     * Open the app's own consent screen for an admin request. The page hands over nothing but the request's id:
     * the screen fetches the request itself and shows what the signed text says, not what the page says.
     */
    @JavascriptInterface
    fun adminPrompt(requestId: String?) = ui {
        if (!host.onPcPage() || !visible) return@ui
        if (requestId == null || !AdminRequest.isId(requestId)) return@ui
        activity.startActivity(AdminActivity.intent(activity, requestId))
    }

    /** Open the app's "Fingerprint key" screen. */
    @JavascriptInterface
    fun adminKey() = ui {
        if (!host.onPcPage() || !visible) return@ui
        activity.startActivity(Intent(activity, AdminKeyActivity::class.java))
    }

    /**
     * Open the app's "Offline" screen: a language model that runs on this phone. The page only asks for the screen;
     * it is told nothing of what is done there, and nothing from the page goes into it.
     */
    @JavascriptInterface
    fun offline() = ui {
        if (!host.onPcPage() || !visible) return@ui
        activity.startActivity(Intent(activity, LocalAiActivity::class.java))
    }

    /**
     * Open the app's "Update Dispatch" screen. The page only asks for the screen: what is on offer is asked of the PC
     * by the screen itself, and nothing is downloaded or installed until you press the button there.
     */
    @JavascriptInterface
    fun update() = ui {
        if (!host.onPcPage() || !visible) return@ui
        activity.startActivity(UpdateActivity.intent(activity))
    }

    /** Toggle true immersive full-screen mode (hides native bottom bar + system bars + keeps screen awake for 3D World/Office). */
    @JavascriptInterface
    fun setFullscreen(on: Boolean) = ui {
        if (!host.onPcPage()) return@ui
        activity.findViewById<android.view.View>(R.id.bar)?.visibility =
            if (on) android.view.View.GONE else android.view.View.VISIBLE
        if (on) {
            activity.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            activity.window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
            val ctrl = activity.window.insetsController
            if (on) {
                ctrl?.hide(android.view.WindowInsets.Type.statusBars() or android.view.WindowInsets.Type.navigationBars())
                ctrl?.systemBarsBehavior = android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            } else {
                ctrl?.show(android.view.WindowInsets.Type.statusBars() or android.view.WindowInsets.Type.navigationBars())
            }
        } else {
            @Suppress("DEPRECATION")
            activity.window.decorView.systemUiVisibility = if (on) {
                android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    android.view.View.SYSTEM_UI_FLAG_FULLSCREEN or
                    android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            } else {
                android.view.View.SYSTEM_UI_FLAG_VISIBLE
            }
        }
    }

    // ------------------------------------------------------------------ what the screen calls (main thread)

    fun onShown() {
        visible = true
    }

    /** The app left the screen: the microphone is never left open behind the user's back. */
    fun onHidden() {
        visible = false
        rest()
    }

    /**
     * Stop listening and speaking (the app was hidden, or the page was covered by the offline screen). A recording
     * already on its way to the PC is left to finish: the user said it, and its "heard" still reaches the page.
     */
    fun rest() {
        val wasListening = discard()
        val wasSpeaking = stopSpeaking()
        if (wasListening || wasSpeaking) idleIfQuiet()
        refreshAwake()
    }

    /** Android's answer to [Host.askForMicrophone]. */
    fun onMicrophonePermission(granted: Boolean) {
        val options = asking ?: return      // the page gave up (stop or cancel) while the question was up
        asking = null
        when {
            !granted -> error("permission", R.string.talk_permission)
            !visible || !host.onPcPage() -> send("idle")
            else -> start(options)
        }
        refreshAwake()
    }

    /** The screen is going away for good. */
    fun shutdown() {
        closed = true
        main.removeCallbacksAndMessages(null)
        discard()
        dropUpload()
        tts?.let {
            it.stop()
            it.shutdown()
        }
        tts = null
        ttsReady = false
        speaking = false
        waitingToSay = null
    }

    // ------------------------------------------------------------------ listening

    /** One recording, and its reports brought back to the main thread. Reports from a dropped recording are ignored. */
    private inner class Take(options: ListenOptions) : Recorder.Listener {
        val recorder = Recorder(options, this)

        private fun mine(block: () -> Unit) = ui { if (take === this) block() }

        override fun onListening() = mine { send("listening") }

        override fun onLevel(level: Float) = mine {
            host.send(event("level").put("level", (level * 100).roundToInt() / 100.0))
        }

        override fun onSpeech() = mine { send("speech") }

        override fun onEnd(end: Recorder.End) = mine {
            take = null
            when (end) {
                is Recorder.End.Recording -> {
                    send("transcribing")
                    upload(end.wav)
                }
                Recorder.End.NoSpeech -> error("no_speech", R.string.talk_no_speech)
                Recorder.End.Unavailable -> error("busy", R.string.talk_mic_unavailable)
                Recorder.End.Discarded -> idleIfQuiet()
            }
            refreshAwake()
        }
    }

    private fun start(options: ListenOptions) {
        stopSpeaking()      // the phone must not record its own voice
        take = Take(options).also {
            it.recorder.start(after = lastRecorder)
            lastRecorder = it.recorder
        }
    }

    /** -> true when there was a recording (or a permission question) to drop. */
    private fun discard(): Boolean {
        val was = take != null || asking != null
        take?.recorder?.discard()
        take = null
        asking = null
        return was
    }

    private fun upload(wav: ByteArray) {
        val call = Api.Call()
        upload = call
        val app = activity.applicationContext
        try {
            io.execute {
                val reply = Link.postBytes(app, pairing, "/api/talk/hear", wav, "audio/wav", call = call)
                ui {
                    if (upload !== call) return@ui      // cancelled meanwhile
                    upload = null
                    heard(reply)
                    refreshAwake()
                }
            }
        } catch (e: RejectedExecutionException) {
            upload = null       // the screen is closing
        }
    }

    private fun dropUpload() {
        val call = upload ?: return
        upload = null
        Thread({ call.cancel() }, "dispatch-cancel").start()     // closing a connection is not for the main thread
    }

    /** The PC's answer to a recording, as an event for the page. */
    private fun heard(reply: Api.Reply) {
        val json = reply.json()
        when {
            // "heard" is exactly the PC's JSON, plus the type.
            reply.code == 200 && json != null -> host.send(json.put("type", "heard"))
            reply.code == 200 -> error("server", R.string.talk_bad_reply)
            reply.code == 401 -> {
                error("server", R.string.talk_unpaired)
                host.unpaired()
            }
            reply.code == 0 -> error("network", R.string.talk_network)
            else -> {
                val said = if (json == null || json.isNull("error")) "" else json.optString("error").trim()
                val message = if (said.isNotEmpty()) activity.getString(R.string.talk_server_said, said.take(200))
                else activity.getString(R.string.talk_server_code, reply.code)
                host.send(event("error").put("code", "server").put("message", message))
            }
        }
    }

    // ------------------------------------------------------------------ speaking

    /** The phone's voice is started the first time it is needed; that takes a moment, so the text waits for it. */
    private fun say(words: String) {
        val engine = tts
        when {
            engine == null -> {
                waitingToSay = words
                // Posted, because Android can report a failure before the constructor has even returned.
                tts = TextToSpeech(activity.applicationContext) { status -> main.post { voiceStarted(status) } }
            }
            !ttsReady -> waitingToSay = words
            else -> utter(engine, words)
        }
    }

    private fun voiceStarted(status: Int) {
        val engine = tts ?: return
        val words = waitingToSay
        waitingToSay = null
        if (status != TextToSpeech.SUCCESS) {
            // Forget this voice, so a later speak() tries again (a voice may have been installed meanwhile).
            engine.shutdown()
            tts = null
            ttsReady = false
            if (words != null) speakError(R.string.speak_unavailable)
        } else {
            ttsReady = true
            engine.setOnUtteranceProgressListener(progress)
            if (words != null) utter(engine, words)     // null: hush() arrived while the voice was starting
        }
        refreshAwake()
    }

    private fun utter(engine: TextToSpeech, words: String) {
        val n = ++utterance
        val chunks = speechChunks(words, min(TextToSpeech.getMaxSpeechInputLength(), 4000) - 100)
        speaking = true
        for ((i, chunk) in chunks.withIndex()) {
            val id = "$n:" + if (i == chunks.lastIndex) LAST else i.toString()
            // The first piece replaces whatever was being said; the rest follow it.
            val queued = engine.speak(chunk, if (i == 0) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD, null, id)
            if (queued != TextToSpeech.SUCCESS) {
                speaking = false
                engine.stop()
                speakError(R.string.speak_failed)
                return
            }
        }
    }

    /** The voice reports from a thread of its own. Only the last piece of the latest speak() ends it. */
    private val progress = object : UtteranceProgressListener() {
        override fun onStart(utteranceId: String?) = Unit

        override fun onDone(utteranceId: String?) {
            if (utteranceId?.endsWith(":$LAST") == true) spoken(utteranceId, failed = false)
        }

        @Deprecated("Older voices report failures here; newer ones use the method below.")
        override fun onError(utteranceId: String?) = spoken(utteranceId, failed = true)

        override fun onError(utteranceId: String?, errorCode: Int) = spoken(utteranceId, failed = true)
    }

    private fun spoken(id: String?, failed: Boolean) = ui {
        // Reports about an older speak(), or one that was hushed, are not news.
        if (!speaking || id == null || !id.startsWith("$utterance:")) return@ui
        speaking = false
        if (failed) {
            tts?.stop()
            speakError(R.string.speak_failed)
        } else {
            send("spoke")
        }
        refreshAwake()
    }

    /** -> true when something was being said, or was about to be. */
    private fun stopSpeaking(): Boolean {
        val was = speaking || waitingToSay != null
        if (speaking && ttsReady) tts?.stop()
        speaking = false
        waitingToSay = null
        return was
    }

    // ------------------------------------------------------------------ helpers

    private fun ui(block: () -> Unit) {
        main.post { if (!closed) block() }
    }

    private fun describe(): String = JSONObject()
        .put("app", "dispatch")
        .put("bridge", 1)
        .put("record", hasMicrophone())
        .put("speak", true)
        .put("offline", LocalAiActivity.supported())
        // What is installed, and that this app has the update screen (CBMNative.update): the page compares the
        // version with the one the PC offers and shows a line when the PC's is newer.
        .put("code", Update.installedCode(activity))
        .put("version", Update.installedName(activity))
        .put("update", true)
        .toString()

    private fun hasMicrophone(): Boolean = activity.packageManager.hasSystemFeature(PackageManager.FEATURE_MICROPHONE)

    private fun event(type: String): JSONObject = JSONObject().put("type", type)

    private fun send(type: String) = host.send(event(type))

    private fun error(code: String, message: Int) =
        host.send(event("error").put("code", code).put("message", activity.getString(message)))

    private fun speakError(message: Int) = host.send(event("speak_error").put("message", activity.getString(message)))

    /** "idle" means nothing at all is going on: not listening, not sending, not speaking. */
    private fun idleIfQuiet() {
        if (!busy()) send("idle")
    }

    private fun busy(): Boolean = take != null || asking != null || upload != null || speaking || waitingToSay != null

    private fun refreshAwake() = host.keepAwake(busy())

    private companion object {
        const val LAST = "end"      // marks the last piece of a speak() in the voice's reports
    }
}
