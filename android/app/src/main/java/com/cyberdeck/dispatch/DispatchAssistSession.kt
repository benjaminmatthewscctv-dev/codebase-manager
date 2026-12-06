package com.cyberdeck.dispatch

import android.app.assist.AssistContent
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.service.voice.VoiceInteractionSession
import android.view.LayoutInflater
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import org.json.JSONObject
import java.util.concurrent.Executors

/**
 * Floating Claude Code-style Assistant bottom sheet shown over any Android app when the user invokes the
 * system Digital Assistant gesture. Sends commands straight to the paired PC's Qwen 4 Dispatcher (or lets the
 * user jump into the full Office or on-device Offline AI).
 */
class DispatchAssistSession(context: Context) : VoiceInteractionSession(context) {
    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var input: EditText? = null
    private var status: TextView? = null
    private var contextLine: TextView? = null
    private var sendBtn: Button? = null
    private var capturedUrl: String? = null
    private var lastTaskId: String? = null

    override fun onCreateContentView(): View {
        val v = LayoutInflater.from(context).inflate(R.layout.assist_sheet, null)
        input = v.findViewById(R.id.assist_input)
        status = v.findViewById(R.id.assist_status)
        contextLine = v.findViewById(R.id.assist_context)
        sendBtn = v.findViewById(R.id.assist_send)

        v.findViewById<View>(R.id.assist_backdrop).setOnClickListener { hide() }
        sendBtn?.setOnClickListener { submit() }
        input?.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) { submit(); true } else false
        }
        v.findViewById<Button>(R.id.assist_open).setOnClickListener {
            val intent = if (lastTaskId != null) MainActivity.openTaskIntent(context, lastTaskId!!)
            else Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startAssistantActivity(intent)
            hide()
        }
        v.findViewById<Button>(R.id.assist_offline).setOnClickListener {
            val intent = Intent(context, LocalAiActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startAssistantActivity(intent)
            hide()
        }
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

    private fun submit() {
        val raw = input?.text?.toString()?.trim().orEmpty()
        if (raw.isEmpty()) return
        val pairing = PairStore.load(context)
        if (pairing == null) {
            showStatus(context.getString(R.string.assist_not_paired))
            return
        }
        val text = if (!capturedUrl.isNullOrBlank() && !raw.contains(capturedUrl!!)) "$raw\n\n(From screen: $capturedUrl)" else raw
        sendBtn?.isEnabled = false
        showStatus(context.getString(R.string.assist_sending))
        io.execute {
            try {
                val body = JSONObject().put("text", text).put("source", "text")
                val reply = Link.post(context.applicationContext, pairing, "/api/dispatch", body)
                val id = if (reply.code in 200..299) reply.json()?.optString("id")?.ifBlank { null } else null
                main.post {
                    sendBtn?.isEnabled = true
                    if (id != null) {
                        lastTaskId = id
                        input?.setText("")
                        showStatus(context.getString(R.string.assist_sent, id))
                    } else if (reply.code == 0) {
                        showStatus(context.getString(R.string.voice_failed_unreachable))
                    } else {
                        showStatus(context.getString(R.string.voice_failed_reply, reply.code.toString()))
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

    private fun showStatus(msg: String) {
        status?.text = msg
        status?.visibility = View.VISIBLE
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }
}
