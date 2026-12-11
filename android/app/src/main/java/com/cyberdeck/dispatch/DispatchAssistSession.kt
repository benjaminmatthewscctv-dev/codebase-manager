package com.cyberdeck.dispatch

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.service.voice.VoiceInteractionSession
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.view.LayoutInflater
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * Floating System Digital Assistant overlay (selectable in Android Settings -> Default Apps -> Digital Assistant).
 * Supports two-way Voice Persona communication:
 * - Live speech-to-text (SpeechRecognizer) to dictate requests hands-free
 * - Automatic Text-to-Speech (TextToSpeech) readback of Dispatcher & Agent replies
 * - Toggle between Qwen 4 Dispatcher and Agent Office chat, plus one-tap Live Debrief
 */
class DispatchAssistSession(context: Context) : VoiceInteractionSession(context) {
    private enum class TargetMode { DISPATCHER, OFFICE }

    private val io = Executors.newCachedThreadPool()
    private val main = Handler(Looper.getMainLooper())
    private val pollGen = AtomicInteger(0)

    private var input: EditText? = null
    private var status: TextView? = null
    private var contextLine: TextView? = null
    private var replyScroll: ScrollView? = null
    private var replyText: TextView? = null
    private var sendBtn: Button? = null
    private var micBtn: Button? = null
    private var modeDispatchBtn: Button? = null
    private var modeOfficeBtn: Button? = null
    private var ttsToggleBtn: Button? = null
    private var debriefBtn: Button? = null

    private var capturedUrl: String? = null
    private var lastTaskId: String? = null
    private var targetMode = TargetMode.DISPATCHER
    private var readAloud = true
    private var listening = false

    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var pendingSpeech: String? = null
    private var recognizer: SpeechRecognizer? = null

    override fun onCreate() {
        super.onCreate()
        tts = TextToSpeech(context.applicationContext) { code ->
            if (code == TextToSpeech.SUCCESS) {
                ttsReady = true
                try {
                    tts?.language = Locale.getDefault()
                    tts?.setSpeechRate(1.03f)
                } catch (_: Exception) {
                }
                val queued = pendingSpeech
                pendingSpeech = null
                if (!queued.isNullOrBlank() && readAloud) speakNow(queued)
            }
        }
    }

    override fun onCreateContentView(): View {
        val v = LayoutInflater.from(context).inflate(R.layout.assist_sheet, null)
        input = v.findViewById(R.id.assist_input)
        status = v.findViewById(R.id.assist_status)
        contextLine = v.findViewById(R.id.assist_context)
        replyScroll = v.findViewById(R.id.assist_reply_scroll)
        replyText = v.findViewById(R.id.assist_reply)
        sendBtn = v.findViewById(R.id.assist_send)
        micBtn = v.findViewById(R.id.assist_mic)
        modeDispatchBtn = v.findViewById(R.id.assist_mode_dispatch)
        modeOfficeBtn = v.findViewById(R.id.assist_mode_office)
        ttsToggleBtn = v.findViewById(R.id.assist_tts_toggle)
        debriefBtn = v.findViewById(R.id.assist_debrief)

        v.findViewById<View>(R.id.assist_backdrop).setOnClickListener { hide() }
        sendBtn?.setOnClickListener { submit(fromVoice = false) }
        micBtn?.setOnClickListener { toggleVoiceInput() }
        debriefBtn?.setOnClickListener { fetchDebrief() }

        modeDispatchBtn?.setOnClickListener { setTargetMode(TargetMode.DISPATCHER) }
        modeOfficeBtn?.setOnClickListener { setTargetMode(TargetMode.OFFICE) }
        ttsToggleBtn?.setOnClickListener {
            readAloud = !readAloud
            if (!readAloud) stopSpeaking()
            updateTtsToggleUi()
        }

        input?.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) {
                submit(fromVoice = false)
                true
            } else false
        }

        v.findViewById<Button>(R.id.assist_open).setOnClickListener {
            stopSpeaking()
            val intent = if (lastTaskId != null) MainActivity.openTaskIntent(context, lastTaskId!!)
            else Intent(context, MainActivity::class.java).apply {
                action = if (targetMode == TargetMode.OFFICE) MainActivity.ACTION_OPEN_OFFICE else MainActivity.ACTION_OPEN_CHAT
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            startAssistantActivity(intent)
            hide()
        }

        v.findViewById<Button>(R.id.assist_offline).setOnClickListener {
            stopSpeaking()
            val intent = Intent(context, LocalAiActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startAssistantActivity(intent)
            hide()
        }

        setTargetMode(TargetMode.DISPATCHER)
        updateTtsToggleUi()
        return v
    }

    override fun onHandleAssist(state: AssistState) {
        super.onHandleAssist(state)
        val uri = state.assistContent?.webUri?.toString()
        if (!uri.isNullOrBlank()) {
            capturedUrl = uri
            main.post {
                contextLine?.text = "Context: $uri"
                contextLine?.visibility = View.VISIBLE
            }
        }
    }

    override fun onHide() {
        stopListening()
        stopSpeaking()
        pollGen.incrementAndGet()
        super.onHide()
    }

    private fun setTargetMode(mode: TargetMode) {
        targetMode = mode
        val accent = context.getColor(R.color.accent)
        val muted = context.getColor(R.color.muted)
        modeDispatchBtn?.setTextColor(if (mode == TargetMode.DISPATCHER) accent else muted)
        modeOfficeBtn?.setTextColor(if (mode == TargetMode.OFFICE) accent else muted)
        input?.hint = if (mode == TargetMode.DISPATCHER) {
            context.getString(R.string.assist_hint)
        } else {
            context.getString(R.string.assist_hint_office)
        }
    }

    private fun updateTtsToggleUi() {
        val accent = context.getColor(R.color.accent)
        val muted = context.getColor(R.color.muted)
        ttsToggleBtn?.text = if (readAloud) "🔊 On" else "🔇 Off"
        ttsToggleBtn?.setTextColor(if (readAloud) accent else muted)
    }

    // ------------------------------------------------------------------ Voice Input (STT)

    private fun toggleVoiceInput() {
        if (listening) {
            stopListening()
            return
        }
        stopSpeaking()
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            showStatus(context.getString(R.string.talk_permission))
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            showStatus(context.getString(R.string.voice_unavailable))
            return
        }
        try {
            recognizer?.destroy()
            val sr = SpeechRecognizer.createSpeechRecognizer(context)
            recognizer = sr
            sr.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    listening = true
                    micBtn?.text = "⏹"
                    showStatus(context.getString(R.string.assist_listening))
                }

                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {
                    showStatus(context.getString(R.string.assist_processing_voice))
                }

                override fun onError(error: Int) {
                    listening = false
                    micBtn?.text = "🎙"
                    if (error != SpeechRecognizer.ERROR_CLIENT && error != SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                        showStatus(context.getString(R.string.talk_no_speech))
                    } else {
                        showStatus(context.getString(R.string.talk_no_speech))
                    }
                }

                override fun onResults(results: Bundle?) {
                    listening = false
                    micBtn?.text = "🎙"
                    val spoken = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull()?.trim().orEmpty()
                    if (spoken.isNotEmpty()) {
                        input?.setText(spoken)
                        input?.setSelection(spoken.length)
                        submit(fromVoice = true)
                    } else {
                        showStatus(context.getString(R.string.talk_no_speech))
                    }
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull()?.trim().orEmpty()
                    if (partial.isNotEmpty()) {
                        input?.setText(partial)
                        input?.setSelection(partial.length)
                    }
                }

                override fun onEvent(eventType: Int, params: Bundle?) {}
            })

            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            }
            sr.startListening(intent)
        } catch (e: Exception) {
            listening = false
            micBtn?.text = "🎙"
            showStatus(e.message ?: context.getString(R.string.voice_unavailable))
        }
    }

    private fun stopListening() {
        listening = false
        micBtn?.text = "🎙"
        try {
            recognizer?.stopListening()
            recognizer?.cancel()
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
    }

    // ------------------------------------------------------------------ Voice Output (TTS)

    private fun speak(text: String) {
        if (!readAloud) return
        val clean = cleanForSpeech(text)
        if (clean.isEmpty()) return
        if (!ttsReady) {
            pendingSpeech = clean
            return
        }
        speakNow(clean)
    }

    private fun speakNow(text: String) {
        try {
            tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "dispatch-assist-${System.currentTimeMillis()}")
        } catch (_: Exception) {
        }
    }

    private fun stopSpeaking() {
        pendingSpeech = null
        try {
            tts?.stop()
        } catch (_: Exception) {
        }
    }

    private fun cleanForSpeech(raw: String): String {
        return raw
            .replace(Regex("```[\\s\\S]*?```"), " code snippet ")
            .replace(Regex("[`*_#>\\[\\]]"), " ")
            .replace(Regex("https?://\\S+"), " link ")
            .replace(Regex("\\s+"), " ")
            .trim()
            .take(520)
    }

    // ------------------------------------------------------------------ Send & Receive

    private fun submit(fromVoice: Boolean) {
        val raw = input?.text?.toString()?.trim().orEmpty()
        if (raw.isEmpty()) return
        val pairing = PairStore.load(context)
        if (pairing == null) {
            val msg = context.getString(R.string.assist_not_paired)
            showStatus(msg)
            speak(msg)
            return
        }
        stopListening()
        stopSpeaking()
        val gen = pollGen.incrementAndGet()
        val text = if (!capturedUrl.isNullOrBlank() && !raw.contains(capturedUrl!!)) {
            "$raw\n\n(From screen: $capturedUrl)"
        } else raw

        sendBtn?.isEnabled = false
        showStatus(
            if (targetMode == TargetMode.OFFICE) context.getString(R.string.assist_sending_office)
            else context.getString(R.string.assist_sending)
        )

        val appCtx = context.applicationContext
        if (targetMode == TargetMode.OFFICE) {
            sendToOffice(appCtx, pairing, text, gen)
        } else {
            sendToDispatcher(appCtx, pairing, text, if (fromVoice) "voice" else "text", gen)
        }
    }

    private fun sendToDispatcher(appCtx: Context, pairing: Pairing, text: String, source: String, gen: Int) {
        io.execute {
            try {
                val body = JSONObject().put("text", text).put("source", source)
                val reply = Link.post(appCtx, pairing, "/api/dispatch", body)
                val json = if (reply.code in 200..299) reply.json() else null
                val id = json?.optString("id")?.ifBlank { null }
                val immediate = extractSpokenOrReply(json)

                main.post {
                    sendBtn?.isEnabled = true
                    if (reply.code == 0) {
                        val msg = context.getString(R.string.voice_failed_unreachable)
                        showStatus(msg)
                        speak(msg)
                    } else if (reply.code !in 200..299) {
                        val msg = context.getString(R.string.voice_failed_reply, reply.code.toString())
                        showStatus(msg)
                        speak(msg)
                    } else {
                        if (id != null) lastTaskId = id
                        input?.setText("")
                        if (!immediate.isNullOrBlank()) {
                            showStatus(context.getString(R.string.assist_replied))
                            showReply(immediate)
                            speak(immediate)
                        } else if (id != null) {
                            showStatus(context.getString(R.string.assist_waiting_reply, id))
                            pollTaskReply(appCtx, pairing, id, gen)
                        } else {
                            showStatus(context.getString(R.string.assist_replied))
                        }
                    }
                }
            } catch (e: Exception) {
                main.post {
                    sendBtn?.isEnabled = true
                    showStatus(e.message ?: context.getString(R.string.voice_failed_unreachable))
                }
            }
        }
    }

    private fun pollTaskReply(appCtx: Context, pairing: Pairing, taskId: String, gen: Int) {
        io.execute {
            val encoded = Uri.encode(taskId)
            for (attempt in 0 until 16) {
                if (pollGen.get() != gen) return@execute
                try {
                    Thread.sleep(1500L)
                } catch (_: InterruptedException) {
                    return@execute
                }
                if (pollGen.get() != gen) return@execute

                try {
                    val r = Link.get(appCtx, pairing, "/api/dispatch/task?id=$encoded", timeoutMs = 5000)
                    if (r.code !in 200..299) continue
                    val j = r.json() ?: continue
                    val taskObj = j.optJSONObject("task") ?: j
                    val state = taskObj.optString("state").lowercase()
                    val answer = extractSpokenOrReply(taskObj) ?: extractSpokenOrReply(j)

                    if (!answer.isNullOrBlank() && (state == "done" || state == "completed" || state == "answered" || state == "failed" || state == "error")) {
                        main.post {
                            if (pollGen.get() != gen) return@post
                            showStatus(if (state == "failed" || state == "error") "Task failed" else context.getString(R.string.assist_replied))
                            showReply(answer)
                            speak(answer)
                        }
                        return@execute
                    } else if (state == "waiting_approval") {
                        val msg = "Task $taskId is waiting for your approval in Dispatch."
                        main.post {
                            if (pollGen.get() != gen) return@post
                            showStatus(msg)
                            showReply(msg)
                            speak(msg)
                        }
                        return@execute
                    }
                } catch (_: Exception) {
                }
            }
            main.post {
                if (pollGen.get() != gen) return@post
                val msg = "Still running on your PC ($taskId). Tap Open Office to watch live."
                showStatus(msg)
                speak("Still running on your PC. Open Dispatch to watch live.")
            }
        }
    }

    private fun sendToOffice(appCtx: Context, pairing: Pairing, text: String, gen: Int) {
        io.execute {
            try {
                // Capture current last message count so we can detect the agents' new reply
                var prevCount = 0
                try {
                    val pre = Link.get(appCtx, pairing, "/api/office", timeoutMs = 4000)
                    prevCount = pre.json()?.optJSONObject("lounge")?.optJSONArray("messages")?.length() ?: 0
                } catch (_: Exception) {
                }

                val r = Link.post(appCtx, pairing, "/api/office/note", JSONObject().put("text", text))
                main.post {
                    sendBtn?.isEnabled = true
                    if (r.code in 200..299) {
                        input?.setText("")
                        showStatus(context.getString(R.string.assist_office_sent))
                    } else if (r.code == 0) {
                        val msg = context.getString(R.string.voice_failed_unreachable)
                        showStatus(msg)
                        speak(msg)
                    } else {
                        val msg = context.getString(R.string.voice_failed_reply, r.code.toString())
                        showStatus(msg)
                        speak(msg)
                    }
                }

                if (r.code !in 200..299) return@execute

                // Poll briefly for the Office agents' reply
                for (attempt in 0 until 5) {
                    if (pollGen.get() != gen) return@execute
                    try {
                        Thread.sleep(2500L)
                    } catch (_: InterruptedException) {
                        return@execute
                    }
                    if (pollGen.get() != gen) return@execute
                    val post = Link.get(appCtx, pairing, "/api/office", timeoutMs = 5000)
                    val msgs = post.json()?.optJSONObject("lounge")?.optJSONArray("messages") ?: continue
                    if (msgs.length() > prevCount) {
                        // Find newest non-user message
                        for (i in msgs.length() - 1 downTo prevCount) {
                            val m = msgs.optJSONObject(i) ?: continue
                            val who = m.optString("from").ifBlank { m.optString("agent") }.trim()
                            val body = m.optString("text").ifBlank { m.optString("body") }.trim()
                            if (body.isNotEmpty() && !who.equals("You", ignoreCase = true) && !who.equals("User", ignoreCase = true)) {
                                val formatted = if (who.isNotEmpty()) "$who: $body" else body
                                main.post {
                                    if (pollGen.get() != gen) return@post
                                    showStatus("Office replied")
                                    showReply(formatted)
                                    speak(formatted)
                                }
                                return@execute
                            }
                        }
                    }
                }
            } catch (e: Exception) {
                main.post {
                    sendBtn?.isEnabled = true
                    showStatus(e.message ?: context.getString(R.string.voice_failed_unreachable))
                }
            }
        }
    }

    private fun fetchDebrief() {
        val pairing = PairStore.load(context)
        if (pairing == null) {
            val msg = context.getString(R.string.assist_not_paired)
            showStatus(msg)
            speak(msg)
            return
        }
        stopListening()
        stopSpeaking()
        val gen = pollGen.incrementAndGet()
        showStatus("Fetching live Agent Debrief…")
        val appCtx = context.applicationContext
        io.execute {
            try {
                val r = Link.get(appCtx, pairing, "/api/office/debrief", timeoutMs = 8000)
                val j = if (r.code in 200..299) r.json() else null
                val summary = j?.optString("summary")?.ifBlank { null }
                    ?: j?.optString("debrief")?.ifBlank { null }
                    ?: j?.optString("text")?.ifBlank { null }
                    ?: j?.optString("message")?.ifBlank { null }
                main.post {
                    if (pollGen.get() != gen) return@post
                    if (!summary.isNullOrBlank()) {
                        showStatus("Live Agent Debrief")
                        showReply(summary)
                        speak(summary)
                    } else if (r.code == 0) {
                        val msg = context.getString(R.string.voice_failed_unreachable)
                        showStatus(msg)
                        speak(msg)
                    } else {
                        showStatus("No debrief available yet.")
                    }
                }
            } catch (e: Exception) {
                main.post {
                    showStatus(e.message ?: context.getString(R.string.voice_failed_unreachable))
                }
            }
        }
    }

    private fun extractSpokenOrReply(j: JSONObject?): String? {
        if (j == null) return null
        val candidates = listOf("spoken", "reply", "answer", "summary", "report", "result", "error")
        for (key in candidates) {
            val v = j.optString(key).trim()
            if (v.isNotEmpty() && v != "null") return v
        }
        return null
    }

    private fun showStatus(msg: String) {
        status?.text = msg
        status?.visibility = View.VISIBLE
    }

    private fun showReply(msg: String) {
        replyText?.text = msg
        replyScroll?.visibility = View.VISIBLE
        replyScroll?.post { replyScroll?.fullScroll(View.FOCUS_DOWN) }
    }

    override fun onDestroy() {
        pollGen.incrementAndGet()
        stopListening()
        stopSpeaking()
        try {
            tts?.shutdown()
        } catch (_: Exception) {
        }
        tts = null
        io.shutdownNow()
        super.onDestroy()
    }
}
