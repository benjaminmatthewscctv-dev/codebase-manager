package com.cyberdeck.dispatch

import android.app.Activity
import android.app.ActivityManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.text.format.Formatter
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import dev.pocketai.engine.DeviceProfile
import dev.pocketai.engine.Engine
import dev.pocketai.engine.Msg
import dev.pocketai.engine.withoutThinking
import java.io.File
import java.util.Locale
import java.util.concurrent.RejectedExecutionException

/**
 * "Offline": a language model that runs on this phone, for when the PC is out of reach or not wanted. The user
 * chooses any GGUF model file on the phone and chats with it. Nothing on this screen uses the network, the
 * pairing or the PC, and what is typed here goes nowhere else.
 *
 * The model runs in llama.cpp through the engine shared with the Pocket AI app (dev.pocketai.engine, built from
 * the folder named by pocketAiDir in gradle.properties). Every engine call is made on Engine.thread; results come
 * back to the main thread with runOnUiThread.
 *
 * A model file is opened through Android's own file picker and loaded straight from the descriptor Android hands
 * over, so the app asks for no storage permission and makes no copy. A model that fits in the phone's memory is
 * loaded into it. One that does not is run from the file instead (Engine.load, keepOnFlash): the part that does
 * not fit is read from storage as it is needed, which is very slow but leaves the rest of the phone alone.
 * The model is let go when the screen is left.
 */
class LocalAiActivity : Activity() {
    /** A model the user can load: one chosen through the picker ([uri]) or a file in the app's own folder ([path]). */
    private data class Model(val name: String, val size: Long, val uri: Uri?, val path: String?)

    private val profile = DeviceProfile.detect()
    private val conversation = ArrayList<Msg>()
    private var engineLine: String? = null      // "engine: android_armv8.6_1" once the engine has started
    private var loaded: String? = null          // the name of the model in memory
    private var working = false                 // loading or writing a reply
    @Volatile private var stop = false          // the user pressed Stop, or the screen is closing

    private lateinit var device: TextView
    private lateinit var status: TextView
    private lateinit var chooser: View
    private lateinit var choose: Button
    private lateinit var models: LinearLayout
    private lateinit var chatScroll: ScrollView
    private lateinit var chat: LinearLayout
    private lateinit var composer: View
    private lateinit var input: EditText
    private lateinit var send: Button
    private lateinit var newChat: Button
    private lateinit var change: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_local_ai)
        fitSystemBars(findViewById(R.id.root))
        device = findViewById(R.id.device)
        status = findViewById(R.id.status)
        chooser = findViewById(R.id.chooser)
        choose = findViewById(R.id.choose)
        models = findViewById(R.id.models)
        chatScroll = findViewById(R.id.chat_scroll)
        chat = findViewById(R.id.chat)
        composer = findViewById(R.id.composer)
        input = findViewById(R.id.input)
        send = findViewById(R.id.send)
        newChat = findViewById(R.id.new_chat)
        change = findViewById(R.id.change)

        choose.setOnClickListener { pick() }
        send.setOnClickListener { if (working) stop = true else send() }
        newChat.setOnClickListener { if (!working) clearChat() }
        change.setOnClickListener {
            if (!working) {
                status.setText(R.string.local_ready)    // the last reply's speed no longer says anything here
                showChooser()
            }
        }

        showChooser()
        startEngine()
    }

    override fun onDestroy() {
        stop = true
        // Leaving the screen lets the model go; a rotation or a fold does not come through here as "finishing".
        if (isFinishing) engine { Engine.unload() }
        super.onDestroy()
    }

    /** Run on the engine's one thread. A screen that is closing may find the thread gone; nothing is owed then. */
    private fun engine(work: () -> Unit) {
        try {
            Engine.thread.execute(work)
        } catch (e: RejectedExecutionException) {
            // The process is shutting down.
        }
    }

    private fun ui(work: () -> Unit) = runOnUiThread { if (!isDestroyed) work() }

    // ------------------------------------------------------------------ the engine

    private fun startEngine() {
        setWorking(true)
        status.setText(R.string.local_starting)
        val dir = applicationInfo.nativeLibraryDir
        engine {
            val line = try {
                Engine.start(dir, profile)
            } catch (e: Throwable) {     // UnsatisfiedLinkError on a phone the app carries no engine for
                null
            }
            ui {
                engineLine = line
                setWorking(false)
                if (line == null) {
                    status.setText(R.string.local_unsupported)
                    choose.isEnabled = false
                    models.removeAllViews()
                } else {
                    device.text = getString(
                        R.string.local_device, profile.name,
                        resources.getQuantityString(R.plurals.local_threads, profile.threads, profile.threads),
                        line.removePrefix("engine: ")
                    )
                    status.setText(R.string.local_ready)
                }
            }
        }
    }

    // ------------------------------------------------------------------ choosing a model

    private fun showChooser() {
        chooser.visibility = View.VISIBLE
        chatScroll.visibility = View.GONE
        composer.visibility = View.GONE
        listModels()
    }

    /** The models used before (press and hold takes one off the list) and the files in the app's own folder. */
    private fun listModels() {
        models.removeAllViews()
        val recent = recent()
        if (recent.isNotEmpty()) {
            models.addView(heading(R.string.local_recent))
            for (m in recent) {
                models.addView(modelButton(m).apply {
                    setOnLongClickListener {
                        if (!working) forget(m)
                        true
                    }
                })
            }
            models.addView(note(R.string.local_recent_hint))
        }
        val own = folderModels()
        if (own.isNotEmpty()) {
            models.addView(heading(R.string.local_folder))
            for (m in own) models.addView(modelButton(m))
        }
    }

    private fun heading(text: Int) = TextView(this).apply {
        setText(text)
        setTextColor(getColor(R.color.muted))
        textSize = 13f
        setPadding(0, dp(22), 0, dp(4))
    }

    private fun note(text: Int) = TextView(this).apply {
        setText(text)
        setTextColor(getColor(R.color.muted))
        textSize = 12f
        setPadding(0, dp(6), 0, 0)
    }

    private fun modelButton(m: Model) = Button(this, null, 0, R.style.TextButton).apply {
        text = getString(R.string.local_model_line, m.name, Formatter.formatShortFileSize(this@LocalAiActivity, m.size))
        gravity = Gravity.START or Gravity.CENTER_VERTICAL
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48))
        setOnClickListener { if (!working && engineLine != null) load(m) }
    }

    /** GGUF files someone put in Android/data/<this app>/files/models (over USB, say). */
    private fun folderModels(): List<Model> {
        val dir = File(getExternalFilesDir(null) ?: return emptyList(), "models")
        dir.mkdirs()
        return dir.listFiles { f -> f.isFile && f.name.endsWith(".gguf", true) }
            ?.sortedBy { it.name.lowercase(Locale.ROOT) }
            ?.map { Model(it.name, it.length(), null, it.path) } ?: emptyList()
    }

    /** Android's own file picker. Any file can be chosen; whether it is a model is found out by loading it. */
    private fun pick() {
        if (working || engineLine == null) return
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(intent, REQ_MODEL)
        } catch (e: ActivityNotFoundException) {
            toast(getString(R.string.file_picker_unavailable))
        }
    }

    @Deprecated("The framework's result callback; this app uses no AndroidX libraries.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_MODEL || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        // Keep the right to read this one file, so it can be loaded again from "Used before" on another day.
        try {
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (e: SecurityException) {
            // This picker gives the file for now only; it loads today and is not offered again later.
        }
        val m = describe(uri)
        remember(m)
        load(m)
    }

    /** The chosen file's name and size, as its provider gives them. */
    private fun describe(uri: Uri): Model {
        var name = uri.lastPathSegment ?: "model"
        var size = 0L
        try {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    if (!c.isNull(0)) name = c.getString(0)
                    if (!c.isNull(1)) size = c.getLong(1)
                }
            }
        } catch (e: Exception) {
            // A provider that will not say: the name from the address will do.
        }
        return Model(name, size, uri, null)
    }

    // ------------------------------------------------------------------ the list of models used before

    private fun prefs() = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun recent(): List<Model> = LocalAiList.parse(prefs().getString(KEY_RECENT, null))
        .map { Model(it.name, it.size, Uri.parse(it.uri), null) }

    private fun remember(m: Model) {
        val uri = m.uri ?: return
        val list = LocalAiList.add(LocalAiList.parse(prefs().getString(KEY_RECENT, null)), LocalAiList.Entry(uri.toString(), m.name, m.size))
        prefs().edit().putString(KEY_RECENT, LocalAiList.format(list)).apply()
    }

    /** Take a model off the list and give back the right to read its file. The file is not touched. */
    private fun forget(m: Model) {
        val uri = m.uri ?: return
        val list = LocalAiList.parse(prefs().getString(KEY_RECENT, null)).filter { it.uri != uri.toString() }
        prefs().edit().putString(KEY_RECENT, LocalAiList.format(list)).apply()
        try {
            contentResolver.releasePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (e: SecurityException) {
            // It was never kept.
        }
        toast(getString(R.string.local_forgot, m.name))
        listModels()
    }

    // ------------------------------------------------------------------ loading

    private fun load(m: Model) {
        setWorking(true)
        status.text = getString(R.string.local_loading, m.name)
        val memory = ActivityManager.MemoryInfo()
        getSystemService(ActivityManager::class.java).getMemoryInfo(memory)
        engine {
            val t0 = System.nanoTime()
            var file: ParcelFileDescriptor? = null
            var info: String? = null
            var problem: String? = null
            var size = m.size
            var onFlash = false
            try {
                if (m.uri != null) {
                    file = contentResolver.openFileDescriptor(m.uri, "r")
                    if (file == null) error(getString(R.string.local_open_failed))
                    if (file.statSize > 0) size = file.statSize      // the file itself knows best
                }
                // A model too large for memory is run from storage instead: slow, but it leaves the phone alone.
                onFlash = !Engine.fitsInMemory(size, memory.availMem, memory.totalMem)
                info = Engine.load(m.path.orEmpty(), file?.fd ?: -1, profile, onFlash)
            } catch (e: IllegalStateException) {
                problem = getString(R.string.local_load_failed, e.message.orEmpty())
            } catch (e: Exception) {            // the file is gone, or the right to read it was taken away
                problem = getString(R.string.local_open_failed)
            } finally {
                try {
                    file?.close()               // the engine made its own copy of the descriptor
                } catch (e: Exception) {
                    // Nothing to do about a descriptor that will not close.
                }
            }
            val seconds = (System.nanoTime() - t0) / 1e9
            val description = info
            val why = problem
            val bytes = size
            val flash = onFlash
            ui {
                setWorking(false)
                if (description == null) {
                    loaded = null
                    status.text = why
                    return@ui
                }
                loaded = m.name
                var line = getString(R.string.local_loaded, description, String.format(Locale.US, "%.1f", seconds))
                if (flash) {
                    line += "\n" + getString(
                        R.string.local_overflow,
                        Formatter.formatShortFileSize(this, bytes), Formatter.formatShortFileSize(this, memory.totalMem)
                    )
                }
                status.text = line
                clearChat()
                chooser.visibility = View.GONE
                chatScroll.visibility = View.VISIBLE
                composer.visibility = View.VISIBLE
            }
        }
    }

    // ------------------------------------------------------------------ the chat

    private fun clearChat() {
        conversation.clear()
        chat.removeAllViews()
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isEmpty() || loaded == null) return
        input.setText("")
        conversation.add(Msg("user", text))
        bubble(text, mine = true)
        val answer = bubble(getString(R.string.local_thinking), mine = false)
        val asked = ArrayList(conversation)
        val raw = StringBuilder()           // the reply as the model writes it; touched on the engine's thread only
        stop = false
        setWorking(true)
        engine {
            var problem: String? = null
            val stats = try {
                Engine.reply(asked, MAX_REPLY_TOKENS, { stop }) { piece ->
                    raw.append(piece)
                    val shown = withoutThinking(raw.toString())
                    ui {
                        answer.text = if (shown.isNullOrEmpty()) getString(R.string.local_thinking) else shown
                        chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }
                    }
                }
            } catch (e: Exception) {
                problem = e.message.orEmpty()
                null
            }
            val said = withoutThinking(raw.toString()).orEmpty().trim()
            val why = problem
            ui {
                setWorking(false)
                if (said.isEmpty()) {
                    // Nothing was said (stopped while thinking, or it failed): the question is taken back too.
                    chat.removeView(answer)
                    if (conversation.isNotEmpty()) conversation.removeAt(conversation.lastIndex)
                    chat.getChildAt(chat.childCount - 1)?.let { chat.removeView(it) }
                    input.setText(text)
                    input.setSelection(text.length)
                } else {
                    answer.text = said
                    conversation.add(Msg("assistant", said))
                }
                status.text = when {
                    why != null -> getString(R.string.local_failed, why)
                    stats != null -> getString(
                        R.string.local_stats,
                        tokens(stats.promptTokens), String.format(Locale.US, "%.0f", stats.promptRate),
                        tokens(stats.replyTokens), String.format(Locale.US, "%.1f", stats.replyRate)
                    )
                    else -> status.text
                }
            }
        }
    }

    /** One message in the chat. The text is shown as plain text and can be selected and copied. */
    private fun bubble(text: String, mine: Boolean): TextView {
        val view = TextView(this).apply {
            this.text = text
            setTextColor(getColor(R.color.text))
            textSize = 16f
            setLineSpacing(dp(3).toFloat(), 1f)
            setTextIsSelectable(true)
            setBackgroundResource(if (mine) R.drawable.bubble_user else R.drawable.bubble_model)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = if (mine) Gravity.END else Gravity.START
                topMargin = dp(8)
                if (mine) marginStart = dp(40) else marginEnd = dp(24)
            }
        }
        chat.addView(view)
        chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }
        return view
    }

    /** While the phone is loading or writing, the buttons that would get in the way are off and the screen stays on. */
    private fun setWorking(now: Boolean) {
        working = now
        val writing = now && loaded != null && composer.visibility == View.VISIBLE
        send.setText(if (writing) R.string.local_stop else R.string.local_send)
        send.isEnabled = !now || writing
        newChat.isEnabled = !now
        change.isEnabled = !now
        choose.isEnabled = !now && engineLine != null
        if (now) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    private fun tokens(count: Int): String = resources.getQuantityString(R.plurals.local_tokens, count, count)

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density + 0.5f).toInt()

    private fun toast(message: String) = Toast.makeText(this, message, Toast.LENGTH_SHORT).show()

    companion object {
        private const val REQ_MODEL = 1
        private const val MAX_REPLY_TOKENS = 2048
        private const val PREFS = "local_ai"
        private const val KEY_RECENT = "recent"

        /** The engine is built for 64-bit ARM phones; on any other the screen can only say so. */
        fun supported(): Boolean = Build.SUPPORTED_ABIS.contains("arm64-v8a")
    }
}

/**
 * The list of models used before, as it is kept in the app's private settings: one model per line, its address,
 * size and name separated by tabs, newest first. Kept apart from the screen so it can be tested.
 */
object LocalAiList {
    data class Entry(val uri: String, val name: String, val size: Long)

    const val MAX = 8

    fun parse(stored: String?): List<Entry> = stored.orEmpty().lines().mapNotNull { line ->
        val parts = line.split('\t', limit = 3)
        val size = parts.getOrNull(1)?.toLongOrNull()
        if (parts.size == 3 && parts[0].isNotEmpty() && size != null) Entry(parts[0], parts[2], size) else null
    }.take(MAX)

    fun format(list: List<Entry>): String =
        list.take(MAX).joinToString("\n") { it.uri + "\t" + it.size + "\t" + clean(it.name) }

    /** [entry] first, and no second line for the same file. */
    fun add(list: List<Entry>, entry: Entry): List<Entry> = (listOf(entry) + list.filter { it.uri != entry.uri }).take(MAX)

    /** A file name may hold anything; a tab or a line end in it would break the list. */
    private fun clean(name: String): String = name.replace('\t', ' ').replace('\n', ' ').replace('\r', ' ')
}
