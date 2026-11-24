package com.cyberdeck.dispatch

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.TextView
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/**
 * "Fingerprint key": this phone's key for approving administrator commands, and where it stands with the PC.
 *
 * Setting up makes the key (see [AdminKey]) and offers its public half to the PC. That alone gives the phone no
 * power: the PC trusts the key only after you run the enrol script at the PC and type the key's number, which is
 * shown here large enough to read from the phone. The number is always worked out on this phone from its own key;
 * what the PC says the number is, is only compared with it.
 *
 * Removing the key takes it out of this phone. The PC goes on trusting it until it is revoked there, and the screen
 * says how.
 */
class AdminKeyActivity : Activity() {
    /** What the PC last said about this phone's key. */
    private enum class Pc { UNKNOWN, ENROLLED, WAITING, UNREACHABLE, OLD, UNPAIRED, ERROR, MISMATCH }

    private val io = Executors.newSingleThreadExecutor()
    private var pairing: Pairing? = null
    private var support = AdminKey.Support.READY
    private var code: String? = null            // this phone's key's number; null when it has no key
    private var removed: String? = null         // the number of the key just removed, for the reminder to revoke it
    private var pc = Pc.UNKNOWN
    private var pcDetail = ""                   // the reply code, or the number the PC worked out, for the message
    private var note: String? = null
    private var working = false

    private lateinit var statusTitle: TextView
    private lateinit var status: TextView
    private lateinit var steps: View
    private lateinit var codeLabel: View
    private lateinit var codeView: TextView
    private lateinit var after: TextView
    private lateinit var notice: TextView
    private lateinit var busy: View
    private lateinit var busyText: TextView
    private lateinit var primary: Button
    private lateinit var remove: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_admin_key)
        fitSystemBars(findViewById(R.id.root))
        statusTitle = findViewById(R.id.status_title)
        status = findViewById(R.id.status)
        steps = findViewById(R.id.steps)
        codeLabel = findViewById(R.id.code_label)
        codeView = findViewById(R.id.code)
        after = findViewById(R.id.after)
        notice = findViewById(R.id.notice)
        busy = findViewById(R.id.busy)
        busyText = findViewById(R.id.busy_text)
        primary = findViewById(R.id.primary)
        remove = findViewById(R.id.remove)
        remove.setOnClickListener { confirmRemove() }
        findViewById<View>(R.id.close).setOnClickListener { finish() }
    }

    override fun onStart() {
        super.onStart()
        // Each time the screen comes back: a fingerprint may have been added in Settings, or the pairing changed.
        pairing = PairStore.load(this)
        look()
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ doing things, off the main thread

    /** Run block on the worker, then then on the main thread, with the buttons at rest and words saying what is going on. */
    private fun <T> work(words: Int, block: () -> T, then: (T) -> Unit) {
        if (working) return
        working = true
        busyText.setText(words)
        draw()
        try {
            io.execute {
                val got = block()
                runOnUiThread {
                    working = false
                    if (!isDestroyed) then(got)
                }
            }
        } catch (e: RejectedExecutionException) {
            working = false     // the screen is closing
        }
    }

    /** What this phone can do and whether it holds a key. A key that a change of fingerprints has ended is removed. */
    private fun look() {
        val ctx = applicationContext
        work(R.string.adminkey_reading, {
            val ended = AdminKey.has() && AdminKey.signer() is AdminKey.Signer.Invalidated
            Triple(AdminKey.support(ctx), AdminKey.code(), ended)
        }) { (can, number, ended) ->
            support = can
            if (number != code) pc = Pc.UNKNOWN
            code = number
            if (ended) note = getString(R.string.admin_key_invalidated)
            if (number != null && pairing != null) check(pressed = false) else draw()
        }
    }

    private fun setUp() {
        val ctx = applicationContext
        note = null
        work(R.string.adminkey_making, { AdminKey.create(ctx) to AdminKey.code() }) { (made, number) ->
            code = number
            pc = Pc.UNKNOWN
            when {
                made == AdminKey.Created.OK && number != null -> {
                    removed = null
                    offer()
                }
                made == AdminKey.Created.NONE_ENROLLED -> {
                    note = getString(R.string.adminkey_why_none_enrolled)
                    draw()
                }
                else -> {
                    note = getString(R.string.adminkey_create_failed)
                    draw()
                }
            }
        }
    }

    /** Hand the PC the public half. This only offers the key; the PC trusts it once it is enrolled there. */
    private fun offer() {
        val p = pairing ?: return draw()
        val app = applicationContext
        work(R.string.adminkey_offering, {
            AdminKey.publicKey()?.let { Link.post(app, p, "/api/elevate/enrol", JSONObject().put("spki", it)) }
        }) { reply ->
            val json = reply?.json()
            val theirs = if (json == null || json.isNull("code")) "" else json.optString("code").trim()
            when {
                reply == null -> note = getString(R.string.adminkey_create_failed)
                reply.code == 200 && json != null && theirs != code -> {
                    // The PC is not talking about the key this phone holds. Its number must not be typed anywhere.
                    pc = Pc.MISMATCH
                    pcDetail = AdminRequest.reveal(theirs.take(24))
                }
                reply.code == 200 && json != null -> pc = if (json.optBoolean("enrolled")) Pc.ENROLLED else Pc.WAITING
                else -> {
                    heard(reply)
                    if (pc == Pc.UNREACHABLE || pc == Pc.ERROR) note = getString(R.string.adminkey_offer_failed)
                }
            }
            draw()
        }
    }

    /** Ask the PC which keys it trusts and look for this one's number among them. */
    private fun check(pressed: Boolean) {
        val p = pairing ?: return draw()
        val mine = code ?: return draw()
        if (pressed) note = null
        val app = applicationContext
        work(R.string.adminkey_checking, { Link.get(app, p, "/api/elevate/state") }) { reply ->
            val json = reply.json()
            when {
                reply.code != 200 || json == null -> {
                    heard(reply)
                    draw()
                }
                AdminRequest.enrolled(json, mine) -> {
                    pc = Pc.ENROLLED
                    draw()
                }
                // The PC is not holding this key for its enrol script (it never arrived, or another took its place).
                AdminRequest.pendingCode(json) != mine -> offer()
                else -> {
                    pc = Pc.WAITING
                    if (pressed) note = getString(R.string.adminkey_not_yet)
                    draw()
                }
            }
        }
    }

    /** A reply that was not the answer hoped for. */
    private fun heard(reply: Api.Reply) {
        pcDetail = reply.code.toString()
        pc = when (reply.code) {
            0 -> Pc.UNREACHABLE
            401 -> Pc.UNPAIRED
            404 -> Pc.OLD
            else -> Pc.ERROR
        }
    }

    private fun confirmRemove() {
        val number = code ?: return
        AlertDialog.Builder(this)
            .setTitle(R.string.adminkey_remove_title)
            .setMessage(getString(R.string.adminkey_remove_message, number))
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.adminkey_remove_confirm) { _, _ -> remove(number) }
            .show()
    }

    private fun remove(number: String) {
        note = null
        work(R.string.adminkey_reading, { AdminKey.delete() }) { gone ->
            if (gone) {
                removed = number
                code = null
                pc = Pc.UNKNOWN
            } else {
                note = getString(R.string.adminkey_remove_failed)
            }
            draw()
        }
    }

    // ------------------------------------------------------------------ what is on screen

    private fun draw() {
        val number = code
        val p = pairing
        val ready = support == AdminKey.Support.READY
        var action: (() -> Unit)? = null
        var actionLabel = R.string.adminkey_check
        var showSteps = false
        var afterWords: String? = null

        if (number == null) {
            when {
                removed != null -> {
                    statusTitle.setText(R.string.adminkey_none_title)
                    status.text = getString(R.string.adminkey_removed, removed)
                }
                !ready -> {
                    statusTitle.setText(R.string.adminkey_unsupported_title)
                    status.text = AdminKey.why(this, support)
                }
                else -> {
                    statusTitle.setText(R.string.adminkey_none_title)
                    status.setText(if (p == null) R.string.adminkey_not_paired else R.string.adminkey_none)
                }
            }
            if (ready && p != null) {
                action = { setUp() }
                actionLabel = R.string.adminkey_setup
            }
        } else {
            if (p != null && pc != Pc.UNPAIRED && pc != Pc.MISMATCH) action = { check(pressed = true) }
            when {
                p == null -> {
                    statusTitle.setText(R.string.adminkey_have_title)
                    status.setText(R.string.adminkey_not_paired)
                }
                pc == Pc.ENROLLED -> {
                    statusTitle.setText(R.string.adminkey_enrolled_title)
                    status.text = getString(R.string.adminkey_enrolled, p.host)
                }
                pc == Pc.WAITING -> {
                    statusTitle.setText(R.string.adminkey_waiting_title)
                    status.visibility = View.GONE
                    showSteps = true
                    afterWords = getString(R.string.adminkey_waiting)
                }
                else -> {
                    statusTitle.setText(R.string.adminkey_have_title)
                    status.text = when (pc) {
                        Pc.UNREACHABLE -> getString(R.string.adminkey_unreachable)
                        Pc.OLD -> getString(R.string.adminkey_old_pc)
                        Pc.UNPAIRED -> getString(R.string.adminkey_unpaired)
                        Pc.MISMATCH -> getString(R.string.adminkey_mismatch, pcDetail)
                        Pc.ERROR -> getString(R.string.adminkey_pc_error, pcDetail.toIntOrNull() ?: 0)
                        else -> ""
                    }
                }
            }
            // The key is here but the phone cannot use it just now (no fingerprint set up, say): better said than found out.
            if (!ready) afterWords = getString(R.string.adminkey_unusable_now, AdminKey.why(this, support))
        }
        if (!showSteps) status.visibility = if (status.text.isNullOrEmpty()) View.GONE else View.VISIBLE
        steps.visibility = if (showSteps) View.VISIBLE else View.GONE
        codeLabel.visibility = if (number != null) View.VISIBLE else View.GONE
        codeView.visibility = if (number != null) View.VISIBLE else View.GONE
        // Two groups to a line for the eye; a screen reader is given the number in one piece.
        codeView.text = AdminRequest.codeLines(number.orEmpty())
        codeView.contentDescription = number
        after.text = afterWords.orEmpty()
        after.visibility = if (afterWords != null) View.VISIBLE else View.GONE
        notice.text = note.orEmpty()
        notice.visibility = if (note != null) View.VISIBLE else View.GONE
        busy.visibility = if (working) View.VISIBLE else View.GONE
        primary.visibility = if (action != null) View.VISIBLE else View.GONE
        primary.setText(actionLabel)
        primary.isEnabled = !working
        primary.setOnClickListener { action?.invoke() }
        remove.visibility = if (number != null) View.VISIBLE else View.GONE
        remove.isEnabled = !working
    }
}
