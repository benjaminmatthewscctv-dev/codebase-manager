package com.cyberdeck.dispatch

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.view.View
import android.widget.Button
import android.widget.TextView
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/**
 * "Update Dispatch": a newer build of this app, offered by the paired PC.
 *
 * The screen asks the PC what it offers, shows the version and size, and does nothing more until you press
 * Download and install. The file comes from the PC over the route in use, is checked ([Update.judge]) and is then
 * handed to Android's installer, which asks you to confirm. Not exported: it is opened by this app's own menu, by
 * the watcher's alert and by the PC's page (CBMNative.update), and none of them can start a download.
 */
class UpdateActivity : Activity() {
    private enum class Step { LOOKING, UNPAIRED, UNREACHABLE, OLD_PC, NOT_HERE, NONE, OFFER, DOWNLOADING, CHECKING, CONFIRM, FAILED }

    private val io = Executors.newSingleThreadExecutor()
    private var pairing: Pairing? = null
    private var step = Step.LOOKING
    private var offer: Update.Offer? = null
    private var problem = ""
    private var percent = 0
    private var call: Api.Call? = null

    private lateinit var title: TextView
    private lateinit var status: TextView
    private lateinit var notes: TextView
    private lateinit var notice: TextView
    private lateinit var busy: View
    private lateinit var busyText: TextView
    private lateinit var primary: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_update)
        fitSystemBars(findViewById(R.id.root))
        title = findViewById(R.id.status_title)
        status = findViewById(R.id.status)
        notes = findViewById(R.id.notes)
        notice = findViewById(R.id.notice)
        busy = findViewById(R.id.busy)
        busyText = findViewById(R.id.busy_text)
        primary = findViewById(R.id.primary)
        primary.setOnClickListener { if (step == Step.OFFER || step == Step.FAILED && offer != null) download() else look() }
        findViewById<View>(R.id.close).setOnClickListener { finish() }
        if (!heard(intent)) look()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        heard(intent)
    }

    override fun onDestroy() {
        call?.let { c -> try { io.execute { c.cancel() } } catch (e: RejectedExecutionException) { /* closing */ } }
        io.shutdown()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ what Android's installer reports

    /** -> true when the intent was the installer's report, not a request to open the screen. */
    private fun heard(intent: Intent?): Boolean {
        if (intent?.action != ACTION_STATUS) return false
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                // Android's own "Do you want to update this app?" screen. Only it can say yes.
                val confirm: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                step = Step.CONFIRM
                try {
                    if (confirm != null) startActivity(confirm) else fail(getString(R.string.update_failed_installer))
                } catch (e: Exception) {
                    fail(getString(R.string.update_failed_installer))
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                // Usually never seen: Android ends this app to replace it. Seen when the same version was put back.
                Update.tidy(this)
                finish()
                return true
            }
            PackageInstaller.STATUS_FAILURE_ABORTED -> {
                step = if (offer != null) Step.OFFER else Step.LOOKING
                if (offer == null) look()
            }
            else -> fail(
                getString(R.string.update_failed_android, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty())
            )
        }
        draw()
        return true
    }

    // ------------------------------------------------------------------ asking the PC

    private fun look() {
        val paired = PairStore.load(this)
        pairing = paired
        if (paired == null) {
            step = Step.UNPAIRED
            draw()
            return
        }
        step = Step.LOOKING
        draw()
        Update.tidy(this)
        val app = applicationContext
        work({ Link.get(app, paired, "/api/app/latest", 8000) }) { reply ->
            val found = if (reply.code == 200) Update.offer(reply.json()) else null
            offer = found
            step = when {
                // The website's front door passes on only the addresses it has been told to, and answers 404 for the
                // rest: over that route a 404 says nothing about the PC's manager.
                reply.code == 404 && Link.route()?.kind == Routes.Kind.WEB -> Step.NOT_HERE
                reply.code == 404 -> Step.OLD_PC
                reply.code != 200 -> Step.UNREACHABLE
                found != null && found.code > Update.installedCode(this) -> Step.OFFER
                else -> Step.NONE
            }
            draw()
        }
    }

    private fun download() {
        val paired = pairing ?: return look()
        val want = offer ?: return look()
        val app = applicationContext
        val file = Update.file(app, want)
        val mine = Api.Call()
        call = mine
        percent = 0
        step = Step.DOWNLOADING
        draw()
        var shownAt = 0L
        work({
            val reply = Link.download(app, paired, "/api/app/apk?code=${want.code}", file, want.size, mine) { got ->
                val now = SystemClock.elapsedRealtime()
                if (now - shownAt > 200) {
                    shownAt = now
                    runOnUiThread {
                        percent = (got * 100 / want.size).toInt().coerceIn(0, 100)
                        if (step == Step.DOWNLOADING) draw()
                    }
                }
            }
            if (reply.code != 200) reply.code to null
            else {
                runOnUiThread {
                    step = Step.CHECKING
                    draw()
                }
                200 to Update.inspect(app, file, want)
            }
        }) { (code, verdict) ->
            call = null
            when {
                code == 409 -> look()           // another build was published meanwhile: show that one
                verdict == null && code == 404 && Link.route()?.kind == Routes.Kind.WEB -> {
                    step = Step.NOT_HERE
                    draw()
                }
                verdict == null -> fail(getString(if (code == 0) R.string.update_failed_download else R.string.update_failed_pc, code))
                verdict != Update.Verdict.OK -> {
                    file.delete()
                    fail(getString(reason(verdict)))
                }
                else -> {
                    step = Step.CONFIRM
                    draw()
                    val done = PendingIntent.getActivity(
                        this, 0, Intent(this, UpdateActivity::class.java).setAction(ACTION_STATUS),
                        PendingIntent.FLAG_UPDATE_CURRENT or
                            (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0),
                    )
                    work({ Update.install(app, file, done) }) { taken ->
                        if (!taken) fail(getString(R.string.update_failed_installer))
                    }
                }
            }
        }
    }

    private fun reason(verdict: Update.Verdict): Int = when (verdict) {
        Update.Verdict.WRONG_FILE -> R.string.update_bad_file
        Update.Verdict.NOT_THIS_APP -> R.string.update_bad_app
        Update.Verdict.NOT_NEWER -> R.string.update_bad_older
        Update.Verdict.OTHER_SIGNER -> R.string.update_bad_signer
        else -> R.string.update_bad_unreadable
    }

    private fun fail(why: String) {
        problem = why
        step = Step.FAILED
        draw()
    }

    private fun <T> work(block: () -> T, then: (T) -> Unit) {
        try {
            io.execute {
                val got = block()
                runOnUiThread { if (!isDestroyed) then(got) }
            }
        } catch (e: RejectedExecutionException) {
            // the screen is closing
        }
    }

    // ------------------------------------------------------------------ drawing

    private fun draw() {
        val have = Update.installedName(this)
        val o = offer
        val working = step == Step.LOOKING || step == Step.DOWNLOADING || step == Step.CHECKING || step == Step.CONFIRM
        title.setText(
            when (step) {
                Step.OFFER, Step.DOWNLOADING, Step.CHECKING, Step.CONFIRM -> R.string.update_title_ready
                Step.NONE -> R.string.update_title_none
                Step.FAILED -> R.string.update_title_failed
                Step.UNPAIRED, Step.UNREACHABLE, Step.OLD_PC, Step.NOT_HERE -> R.string.update_title_unknown
                Step.LOOKING -> R.string.update_title_looking
            }
        )
        status.text = when (step) {
            Step.UNPAIRED -> getString(R.string.update_unpaired)
            Step.UNREACHABLE -> getString(R.string.update_unreachable, have)
            Step.OLD_PC -> getString(R.string.update_old_pc, have)
            Step.NOT_HERE -> getString(R.string.update_not_here, have)
            Step.NONE -> getString(R.string.update_none, have)
            Step.LOOKING -> getString(R.string.update_have, have)
            Step.FAILED -> problem
            else -> if (o == null) "" else getString(
                R.string.update_offer, o.name, have, Update.megabytes(o.size),
                Link.shown()?.let { Link.label(this, it.kind) } ?: getString(R.string.update_your_pc),
            )
        }
        val showNotes = o != null && o.notes.isNotEmpty() && step != Step.NONE && step != Step.FAILED
        notes.text = if (showNotes) o!!.notes else ""
        notes.visibility = if (showNotes) View.VISIBLE else View.GONE
        notice.visibility = if (step == Step.OFFER || step == Step.CONFIRM) View.VISIBLE else View.GONE
        notice.setText(if (step == Step.CONFIRM) R.string.update_confirm_hint else R.string.update_offer_hint)
        busy.visibility = if (working) View.VISIBLE else View.GONE
        busyText.text = when (step) {
            Step.DOWNLOADING -> getString(R.string.update_downloading, percent)
            Step.CHECKING -> getString(R.string.update_checking)
            Step.CONFIRM -> getString(R.string.update_confirming)
            else -> getString(R.string.update_looking)
        }
        primary.visibility = if (working || step == Step.UNPAIRED) View.GONE else View.VISIBLE
        primary.setText(
            when {
                step == Step.OFFER -> R.string.update_install
                step == Step.FAILED && o != null -> R.string.update_again
                else -> R.string.update_look_again
            }
        )
    }

    companion object {
        private const val ACTION_STATUS = "com.cyberdeck.dispatch.UPDATE_STATUS"

        fun intent(ctx: Context): Intent = Intent(ctx, UpdateActivity::class.java)
    }
}
