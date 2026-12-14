package com.cyberdeck.dispatch

import android.app.Activity
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import java.util.concurrent.Executors

/**
 * First run, and "Pair again": paste the pairing link from the PC and press Pair. A link shared to the app
 * (ACTION_SEND) or opened as codemap://... only fills the field; the user still decides whether to pair.
 */
class PairActivity : Activity() {
    private val io = Executors.newSingleThreadExecutor()
    private lateinit var link: EditText
    private lateinit var error: TextView
    private lateinit var pair: Button
    private lateinit var paste: Button
    private lateinit var busy: View
    private lateinit var glob: GlobView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_pair)
        fitSystemBars(findViewById(R.id.root))
        link = findViewById(R.id.link)
        error = findViewById(R.id.error)
        pair = findViewById(R.id.pair)
        paste = findViewById(R.id.paste)
        busy = findViewById(R.id.busy)
        glob = findViewById(R.id.glob)

        pair.setOnClickListener { pair() }
        paste.setOnClickListener { pasteFromClipboard() }
        // The model on the phone itself needs no PC, so it can be used before (or without) pairing.
        findViewById<Button>(R.id.local).apply {
            visibility = if (LocalAiActivity.supported()) View.VISIBLE else View.GONE
            setOnClickListener { startActivity(Intent(this@PairActivity, LocalAiActivity::class.java)) }
        }
        link.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_DONE) {
                pair()
                true
            } else false
        }

        val current = PairStore.load(this)
        if (current != null) {
            findViewById<TextView>(R.id.replace_note).apply {
                text = getString(R.string.pair_replace, current.host)
                visibility = View.VISIBLE
            }
            findViewById<Button>(R.id.cancel).apply {
                visibility = View.VISIBLE
                setOnClickListener { finish() }
            }
        }
        if (savedInstanceState == null) prefill(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        prefill(intent)
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    private fun prefill(intent: Intent?) {
        val text = when (intent?.action) {
            Intent.ACTION_SEND -> intent.getStringExtra(Intent.EXTRA_TEXT)
            Intent.ACTION_VIEW -> intent.dataString
            else -> null
        }
        PairLink.firstLink(text)?.let {
            link.setText(it)
            error.visibility = View.GONE      // what was wrong with the link before says nothing about this one
        }
    }

    private fun pasteFromClipboard() {
        val clip = getSystemService(ClipboardManager::class.java).primaryClip
        val text = if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(this)?.toString() else null
        if (text.isNullOrBlank()) {
            Toast.makeText(this, R.string.pair_clipboard_empty, Toast.LENGTH_SHORT).show()
        } else {
            link.setText(PairLink.firstLink(text) ?: text.trim())
            error.visibility = View.GONE
        }
    }

    private fun pair() {
        when (val parsed = PairLink.parse(link.text.toString())) {
            is PairLink.Result.NotALink -> fail(getString(R.string.pair_error_link))
            is PairLink.Result.NotTailnet -> fail(getString(R.string.pair_error_tailnet))
            is PairLink.Result.Ok -> check(parsed.pairing)
        }
    }

    /**
     * The link is only believed once the PC answers /api/state for its token. Pairing always goes to the address in
     * the link itself: the PC's other routes are learnt afterwards, over a connection that is already trusted.
     */
    private fun check(pairing: Pairing) {
        setBusy(true)
        io.execute {
            val reply = Api.get(pairing, "/api/state")
            val accepted = reply.code == 200 && reply.json() != null
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                setBusy(false)
                when {
                    accepted -> finishPairing(pairing)
                    reply.code == 401 || reply.code == 403 -> fail(getString(R.string.pair_error_invalid))
                    reply.code == 0 -> fail(getString(R.string.pair_error_unreachable))
                    else -> fail(getString(R.string.pair_error_unexpected, reply.code))
                }
            }
        }
    }

    private fun finishPairing(pairing: Pairing) {
        // Nothing from a previous PC (its cookie, its page storage) carries over to the new one.
        CookieManager.getInstance().removeAllCookies(null)
        WebStorage.getInstance().deleteAllData()
        if (!PairStore.save(this, pairing)) {
            fail(getString(R.string.pair_error_store))
            return
        }
        // Routes and a pin learnt from the PC paired before are not this PC's.
        Link.forget()
        link.setText("")
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        finish()
    }

    private fun fail(message: String) {
        error.text = message
        error.visibility = View.VISIBLE
    }

    private fun setBusy(on: Boolean) {
        busy.visibility = if (on) View.VISIBLE else View.GONE
        glob.energy = if (on) 0.9f else 0.3f   // the threads get busy while the PC is being asked
        pair.isEnabled = !on
        paste.isEnabled = !on
        link.isEnabled = !on
        if (on) error.visibility = View.GONE
    }

    companion object {
        /**
         * The intent that opens this screen. Text shared to the app (ACTION_SEND) is carried along, so that the
         * link in it fills the field; anything else opens the screen empty.
         */
        fun intentFor(ctx: Context, from: Intent?): Intent {
            val open = Intent(ctx, PairActivity::class.java)
            val shared = sharedText(from?.action, from?.getStringExtra(Intent.EXTRA_TEXT))
            if (shared != null) {
                open.action = Intent.ACTION_SEND
                open.type = "text/plain"
                open.putExtra(Intent.EXTRA_TEXT, shared)
            }
            return open
        }

        /** The text of a share that is worth passing on: null unless something was shared and it is not blank. */
        fun sharedText(action: String?, text: String?): String? =
            if (action == Intent.ACTION_SEND) text?.trim()?.takeIf { it.isNotEmpty() } else null
    }
}
