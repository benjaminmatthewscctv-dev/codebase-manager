package com.cyberdeck.dispatch

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.View
import android.view.WindowManager
import android.view.textclassifier.TextClassifier
import android.widget.Button
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.security.Signature
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/**
 * The consent screen for one administrator command on the PC: what would run, where, why and who asked, with
 * "Don't allow" and "Allow with fingerprint". It is a native screen and not part of the PC's page on purpose: the
 * page is drawn by the very program whose requests are being judged.
 *
 * The rules it keeps:
 * - Everything shown about the request is read out of the one text that gets signed ([AdminRequest.parse]). The
 *   other fields of the PC's reply are used only for where the request stands and, afterwards, how it ended.
 * - That text is fixed the first time it is shown. If the PC later sends a different text for the same request,
 *   nothing is signed and the screen says so.
 * - A signature is made in one place only, [authenticate]'s success callback, with a signature object the system's
 *   fingerprint dialog has just unlocked for this request. The key itself refuses anything else (see [AdminKey]).
 * - Other apps cannot open this screen (it is not exported), it does nothing unless the phone is paired, and it
 *   cannot be captured or drawn over.
 *
 * Its calls go to the PC over whichever route is in use (Link). That changes how the PC is reached and nothing
 * about what is shown or signed: the signature is checked by the helper on the PC, not by the connection.
 */
class AdminActivity : Activity() {
    private enum class Mode { LOADING, ASK, SENDING, RUNNING, ENDED, PROBLEM }

    private val io = Executors.newCachedThreadPool()
    private val main = Handler(Looper.getMainLooper())
    private var pairing: Pairing? = null
    private var id = ""

    private var mode = Mode.LOADING
    private var shown: AdminRequest.Shown? = null   // what is on screen; once set, the text to sign never changes
    private var spoiled = false                     // the PC sent text that cannot be trusted: no approving here
    private var deniable = false                    // in PROBLEM: the request still waits, so it can be turned down
    private var clockOffsetMs = 0L                  // the PC's clock minus this phone's
    private var round = 0                           // counts questions to the PC; answers to older ones are dropped
    private var held: Api.Call? = null              // the call the PC is holding open until the request moves on
    private var lastFollow = 0L                     // when the last such call was made
    private var prompt: CancellationSignal? = null  // the fingerprint dialog, while it is up
    private var preparing = false                   // the key is being got ready for the dialog
    private var sending = ""                        // what is being sent, in words, while in SENDING
    private var onScreen = false
    private var wentToKey = false
    private var linkLost = false
    private var notice: String? = null
    private var noticeOffersKey = false

    private lateinit var scroll: ScrollView
    private lateinit var title: TextView
    private lateinit var sub: TextView
    private lateinit var details: View
    private lateinit var result: View
    private lateinit var resultTitle: TextView
    private lateinit var resultDetail: TextView
    private lateinit var outputLabel: View
    private lateinit var outputNote: TextView
    private lateinit var output: TextView
    private lateinit var noticeView: TextView
    private lateinit var working: View
    private lateinit var workingText: TextView
    private lateinit var allow: Button
    private lateinit var deny: Button
    private lateinit var retry: Button
    private lateinit var key: Button
    private lateinit var close: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Not in screenshots, recordings or the recent-apps picture; and, where Android can do it, no other app's
        // window on top of this one, so nothing can paint a different command over the real one.
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            try {
                window.setHideOverlayWindows(true)
            } catch (e: RuntimeException) {
                // Android would not; the Allow button still ignores presses that come through another window.
            }
        }
        setContentView(R.layout.activity_admin)
        fitSystemBars(findViewById(R.id.root))

        scroll = findViewById(R.id.scroll)
        title = findViewById(R.id.title)
        sub = findViewById(R.id.sub)
        details = findViewById(R.id.details)
        result = findViewById(R.id.result)
        resultTitle = findViewById(R.id.result_title)
        resultDetail = findViewById(R.id.result_detail)
        outputLabel = findViewById(R.id.output_label)
        outputNote = findViewById(R.id.output_note)
        output = findViewById(R.id.output)
        noticeView = findViewById(R.id.notice)
        working = findViewById(R.id.working)
        workingText = findViewById(R.id.working_text)
        allow = findViewById(R.id.allow)
        deny = findViewById(R.id.deny)
        retry = findViewById(R.id.retry)
        key = findViewById(R.id.key)
        close = findViewById(R.id.close)

        // Text from the PC is text and nothing more: selecting it must not offer to open, dial or look up anything.
        for (view in arrayOf(R.id.command, R.id.folder, R.id.reason, R.id.asked, R.id.result_detail, R.id.output)) {
            findViewById<TextView>(view).setTextClassifier(TextClassifier.NO_OP)
        }

        allow.setOnClickListener { allow() }
        deny.setOnClickListener { deny() }
        retry.setOnClickListener { load() }
        key.setOnClickListener {
            wentToKey = true
            startActivity(Intent(this, AdminKeyActivity::class.java))
        }
        close.setOnClickListener { finish() }

        val wanted = intent?.getStringExtra(EXTRA_ID)
        if (wanted == null || !AdminRequest.isId(wanted)) {
            finish()
            return
        }
        id = wanted
        pairing = PairStore.load(this)
        if (pairing == null) {
            problem(R.string.admin_not_paired_title, getString(R.string.admin_not_paired))
        } else {
            showLoading()
        }
    }

    override fun onStart() {
        super.onStart()
        onScreen = true
        if (pairing == null || spoiled) return
        if (wentToKey) {
            // Whatever was wrong with the key may have been put right there.
            wentToKey = false
            notice = null
            noticeOffersKey = false
        }
        when (mode) {
            Mode.ENDED -> Unit
            Mode.SENDING -> tick()      // the PC's answer is still on its way
            else -> load()
        }
    }

    override fun onStop() {
        onScreen = false
        main.removeCallbacks(ticker)
        // Stop asking the PC while nobody is looking. An approval or refusal already sent is left to finish.
        if (mode != Mode.SENDING) round++
        dropHeld()
        super.onStop()
    }

    override fun onDestroy() {
        cancelPrompt()
        main.removeCallbacksAndMessages(null)
        dropHeld()
        io.shutdownNow()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ asking the PC

    private fun requestPath(more: String = ""): String = "/api/elevate/request?id=$id$more"

    private fun pcNow(): Long = System.currentTimeMillis() + clockOffsetMs

    private fun work(block: () -> Unit) {
        try {
            io.execute(block)
        } catch (e: RejectedExecutionException) {
            // The screen is closing.
        }
    }

    /** Back on the main thread, unless the screen has gone or the question has been overtaken by a newer one. */
    private fun answer(mine: Int, block: () -> Unit) = runOnUiThread { if (!isDestroyed && mine == round) block() }

    private fun dropHeld() {
        val call = held ?: return
        held = null
        Thread({ call.cancel() }, "dispatch-cancel").start()     // closing a connection is not for the main thread
    }

    /** Fetch the request as it stands now. */
    private fun load() {
        val p = pairing ?: return
        val mine = ++round
        dropHeld()
        if (mode == Mode.LOADING || mode == Mode.PROBLEM) showLoading()
        val app = applicationContext
        work {
            val reply = Link.get(app, p, requestPath())
            answer(mine) { took(reply) }
        }
    }

    /**
     * Wait for the request to move on from `seen` (the PC holds the call open until it does), so that a decision
     * made elsewhere, an expiry or the command's end shows here without anyone pressing anything.
     */
    private fun follow(seen: String) {
        val p = pairing ?: return
        val mine = ++round
        dropHeld()
        if (!onScreen) return
        // The PC holds the call until there is news. Should one answer at once with none, the next still waits its turn.
        val early = lastFollow + MIN_GAP_MS - SystemClock.elapsedRealtime()
        if (early > 0) {
            main.postDelayed({ if (mine == round && !isDestroyed) follow(seen) }, early)
            return
        }
        lastFollow = SystemClock.elapsedRealtime()
        val call = Api.Call()
        held = call
        val app = applicationContext
        work {
            val reply = Link.get(app, p, requestPath("&wait=$WAIT_S&seen=$seen"), 8000, (WAIT_S + 10) * 1000, call)
            answer(mine) {
                held = null
                if (reply.code == 0) {
                    linkLost = true
                    if (mode == Mode.ASK || mode == Mode.RUNNING) drawNotice()
                    main.postDelayed({ if (mine == round && !isDestroyed) follow(seen) }, RETRY_MS)
                } else {
                    took(reply)
                }
            }
        }
    }

    private fun took(reply: Api.Reply) {
        val json = reply.json()
        when {
            reply.code == 200 && json != null -> {
                if (reply.date > 0) clockOffsetMs = AdminRequest.clockOffsetMs(reply.date, System.currentTimeMillis())
                accept(json)
            }
            reply.code == 200 ->
                problem(R.string.admin_pc_error_title, getString(R.string.talk_bad_reply), canRetry = true)
            reply.code == 0 ->
                problem(R.string.admin_unreachable_title, getString(R.string.admin_unreachable), canRetry = true)
            reply.code == 401 -> problem(R.string.state_unpaired, getString(R.string.state_unpaired_message))
            reply.code == 404 -> problem(R.string.admin_unknown_title, getString(R.string.admin_unknown) + said(reply))
            else -> problem(
                R.string.admin_pc_error_title, getString(R.string.admin_pc_error, reply.code) + said(reply), canRetry = true,
            )
        }
    }

    /** The PC's own words for a refusal, for showing under ours. They are shown as text, like everything from the PC. */
    private fun said(reply: Api.Reply): String {
        val words = reply.json()?.let { text(it, "error") }.orEmpty()
        return if (words.isEmpty()) "" else "\n\n" + getString(R.string.admin_pc_said, AdminRequest.reveal(words.take(300)))
    }

    /** JSON null arrives from optString as the word "null"; treat it as absent. */
    private fun text(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key).trim()

    /** The PC's account of the request: fix what is shown (the first time), then show where it stands. */
    private fun accept(json: JSONObject) {
        val state = text(json, "state")
        val parsed = AdminRequest.parse(if (json.isNull("signed")) null else json.optString("signed"))
        val fixed = shown
        if (parsed == null || parsed.id != id || (fixed != null && fixed.signed != parsed.signed)) {
            // Not readable for certain, or not the text that was shown before: nothing here can be approved any more.
            val changed = fixed != null && parsed != null && parsed.id == id
            shown = null
            spoiled = true
            problem(
                if (changed) R.string.admin_changed_title else R.string.admin_unreadable_title,
                getString(if (changed) R.string.admin_changed else R.string.admin_unreadable),
                canDeny = state == "waiting",
            )
            return
        }
        if (fixed == null) {
            shown = parsed
            describe(parsed)
        }
        linkLost = false
        when (state) {
            "waiting" -> resume()
            "running" -> showRunning(parsed)
            "done", "failed" -> showFinished(state, json)
            "denied" -> showDenied()
            "expired" -> showExpired()
            else -> problem(
                R.string.admin_pc_error_title, getString(R.string.admin_state_unknown, AdminRequest.reveal(state.take(40))),
                canRetry = true,
            )
        }
    }

    // ------------------------------------------------------------------ what is on screen

    /** Fill in the request. Every word of it comes from the text that would be signed. */
    private fun describe(s: AdminRequest.Shown) {
        findViewById<TextView>(R.id.command_label).setText(
            if (s.grant != null) R.string.admin_label_grant else R.string.admin_label_command
        )
        // A desktop request runs nothing, so it has no folder to run in.
        val folderRow = if (s.grant != null) View.GONE else View.VISIBLE
        findViewById<View>(R.id.folder_label).visibility = folderRow
        findViewById<TextView>(R.id.command).text = AdminRequest.reveal(s.command)
        val concealed = AdminRequest.concealedCount(s.command)
        findViewById<TextView>(R.id.command_warning).apply {
            text = resources.getQuantityString(R.plurals.admin_command_concealed, concealed, concealed)
            visibility = if (concealed > 0) View.VISIBLE else View.GONE
        }
        // A long command is shown whole, so say how long it is: the dangerous part may be far down.
        val lines = s.command.count { it == '\n' } + 1
        findViewById<TextView>(R.id.command_note).apply {
            text = resources.getQuantityString(R.plurals.admin_command_size, lines, lines, s.command.length)
            visibility = if (lines > LONG_LINES || s.command.length > LONG_CHARS) View.VISIBLE else View.GONE
        }
        findViewById<TextView>(R.id.folder).apply {
            visibility = folderRow
            text = if (s.cwd.isBlank()) getString(R.string.admin_no_folder) else AdminRequest.reveal(s.cwd)
        }
        findViewById<TextView>(R.id.reason).text =
            if (s.reason.isBlank()) getString(R.string.admin_no_reason) else AdminRequest.reveal(s.reason)
        val by = AdminRequest.reveal(s.askedBy)
        val task = s.task?.let { AdminRequest.reveal(it) }
        findViewById<TextView>(R.id.asked).text = when {
            by.isNotBlank() && task != null -> getString(R.string.admin_asked_task, by, task)
            task != null -> getString(R.string.admin_asked_task_only, task)
            by.isNotBlank() -> by
            else -> getString(R.string.admin_no_asker)
        }
        findViewById<TextView>(R.id.request_id).text = getString(R.string.admin_request_id, s.id)
    }

    /** A title that names the PC, once the request has said which PC it is for. */
    private fun heading(withHost: Int): String =
        shown?.let { getString(withHost, AdminRequest.reveal(it.host)) } ?: getString(R.string.admin_title_plain)

    /** True when what is on screen asks for the PC's desktop and not for a command (read from the signed text). */
    private fun grant(): Boolean = shown?.grant != null

    /** One of two wordings: for a command to run, or for control of the desktop. */
    private fun words(command: Int, desktop: Int): Int = if (grant()) desktop else command

    private fun clear() {
        sub.visibility = View.GONE
        result.visibility = View.GONE
        working.visibility = View.GONE
        noticeView.visibility = View.GONE
        for (button in arrayOf(allow, deny, retry, key, close)) button.visibility = View.GONE
        details.visibility = if (shown != null) View.VISIBLE else View.GONE
    }

    private fun busy(words: String) {
        workingText.text = words
        working.visibility = View.VISIBLE
    }

    private fun drawNotice() {
        val words = notice ?: if (linkLost) getString(R.string.admin_link_lost) else null
        noticeView.text = words
        noticeView.visibility = if (words != null) View.VISIBLE else View.GONE
        key.visibility = if (notice != null && noticeOffersKey) View.VISIBLE else View.GONE
    }

    private fun showLoading() {
        mode = Mode.LOADING
        clear()
        title.text = heading(words(R.string.admin_title_other, R.string.grant_title_other))
        busy(getString(R.string.admin_loading))
        close.visibility = View.VISIBLE
    }

    /** The question itself (ASK), and the same screen with its buttons at rest while an answer is sent (SENDING). */
    private fun drawAsk() {
        clear()
        title.text = heading(words(R.string.admin_title_ask, R.string.grant_title_ask))
        allow.setText(words(R.string.admin_allow, R.string.grant_allow))
        if (shown != null) {
            sub.visibility = View.VISIBLE
            allow.visibility = View.VISIBLE
            allow.isEnabled = mode == Mode.ASK && prompt == null && !preparing
        }
        deny.visibility = View.VISIBLE
        deny.isEnabled = mode == Mode.ASK
        if (mode == Mode.SENDING) busy(sending) else if (preparing) busy(getString(R.string.admin_preparing))
        drawNotice()
    }

    /** The request is waiting and can be read and decided. Also where the screen returns after a failed attempt. */
    private fun resume() {
        val s = shown
        when {
            s == null -> problem(R.string.admin_unreadable_title, getString(R.string.admin_unreadable), canDeny = true)
            AdminRequest.expired(s.exp, pcNow()) -> showExpired()
            else -> {
                mode = Mode.ASK
                drawAsk()
                tick()
                follow("waiting")
            }
        }
    }

    /** The countdown to the request's expiry, on the PC's clock. At zero the question is withdrawn. */
    private val ticker = object : Runnable {
        override fun run() {
            val s = shown ?: return
            if (mode != Mode.ASK && mode != Mode.SENDING) return
            val left = AdminRequest.secondsLeft(s.exp, pcNow())
            sub.text = getString(R.string.admin_expires_in, AdminRequest.countdown(left))
            // While an answer is on its way the PC decides whether it came in time.
            if (left == 0L && mode == Mode.ASK) {
                showExpired()
                return
            }
            main.postDelayed(this, 500)
        }
    }

    private fun tick() {
        main.removeCallbacks(ticker)
        ticker.run()
    }

    private fun showRunning(s: AdminRequest.Shown) {
        mode = Mode.RUNNING
        cancelPrompt()
        main.removeCallbacks(ticker)
        notice = null
        clear()
        title.text = heading(R.string.admin_title_running)
        busy(getString(R.string.admin_running, AdminRequest.reveal(s.host)))
        close.visibility = View.VISIBLE
        drawNotice()
        follow("running")
    }

    /** The command ran, or could not be run: the exit code and the end of what it printed. */
    private fun showFinished(state: String, json: JSONObject) {
        if (grant() && state == "done") {
            // Nothing ran, so there is no exit code and no output: say what was allowed and how it ends.
            return showEnd(R.string.grant_done_title, getString(R.string.grant_done_detail), null)
        }
        val res = json.optJSONObject("result")
        val lines = ArrayList<String>()
        if (res != null && !res.isNull("exit")) {
            val exit = res.optInt("exit")
            val seconds = res.optDouble("seconds", Double.NaN)
            lines.add(
                if (seconds.isNaN()) getString(R.string.admin_exit, exit)
                else getString(R.string.admin_exit_seconds, exit, String.format(Locale.getDefault(), "%.1f", seconds))
            )
        }
        val error = text(json, "error")
        if (state == "failed" && error.isNotEmpty()) {
            lines.add(getString(R.string.admin_pc_said, AdminRequest.reveal(error.take(600))))
        }
        val printed = if (res == null || res.isNull("output")) null else AdminRequest.tail(res.optString("output"), MAX_OUTPUT)
        showEnd(
            if (state == "done") R.string.admin_done_title else R.string.admin_failed_title, lines.joinToString("\n"), printed,
        )
    }

    private fun showExpired() = showEnd(
        R.string.admin_expired_title, getString(words(R.string.admin_expired_detail, R.string.grant_expired_detail)), null,
    )

    private fun showDenied() = showEnd(
        R.string.admin_denied_title, getString(words(R.string.admin_denied_detail, R.string.grant_denied_detail)), null,
    )

    /** The request is over, one way or another. Nothing more is asked of the PC. */
    private fun showEnd(headline: Int, detail: String, printed: AdminRequest.Tail?) {
        mode = Mode.ENDED
        round++
        dropHeld()
        cancelPrompt()
        main.removeCallbacks(ticker)
        notice = null
        clear()
        title.text = heading(words(R.string.admin_title_other, R.string.grant_title_other))
        result.visibility = View.VISIBLE
        resultTitle.setText(headline)
        resultDetail.text = detail
        resultDetail.visibility = if (detail.isEmpty()) View.GONE else View.VISIBLE
        val some = if (printed != null) View.VISIBLE else View.GONE
        outputLabel.visibility = some
        output.visibility = some
        outputNote.visibility = View.GONE
        if (printed != null) {
            output.text =
                if (printed.text.isBlank()) getString(R.string.admin_output_none) else AdminRequest.reveal(printed.text)
            if (printed.cut) {
                // Never cut without saying so.
                outputNote.text = resources.getQuantityString(
                    R.plurals.admin_output_cut, printed.total, printed.text.length, printed.total,
                )
                outputNote.visibility = View.VISIBLE
            }
        }
        close.visibility = View.VISIBLE
        scroll.scrollTo(0, 0)
    }

    private fun problem(headline: Int, message: String, canRetry: Boolean = false, canDeny: Boolean = false) {
        mode = Mode.PROBLEM
        deniable = canDeny
        cancelPrompt()
        main.removeCallbacks(ticker)
        clear()
        title.setText(headline)
        sub.text = message
        sub.visibility = View.VISIBLE
        retry.visibility = if (canRetry) View.VISIBLE else View.GONE
        deny.visibility = if (canDeny) View.VISIBLE else View.GONE
        deny.isEnabled = true
        close.visibility = View.VISIBLE
        scroll.scrollTo(0, 0)
    }

    /** Say something went wrong without leaving the question: you can read it and try again. */
    private fun say(words: String, offerKey: Boolean = false) {
        notice = words
        noticeOffersKey = offerKey
        if (mode == Mode.ASK) drawAsk()
    }

    // ------------------------------------------------------------------ allowing

    private fun allow() {
        val s = shown ?: return
        if (mode != Mode.ASK || prompt != null || preparing) return
        notice = null
        noticeOffersKey = false
        if (AdminRequest.expired(s.exp, pcNow())) {
            showExpired()
            return
        }
        val support = AdminKey.support(this)
        if (support != AdminKey.Support.READY || Build.VERSION.SDK_INT < Build.VERSION_CODES.P) {
            say(AdminKey.why(this, support), offerKey = true)
            return
        }
        preparing = true
        drawAsk()
        work {
            val signer = AdminKey.signer()
            runOnUiThread {
                preparing = false
                if (isDestroyed || mode != Mode.ASK || shown !== s) return@runOnUiThread
                when (signer) {
                    is AdminKey.Signer.Ready -> authenticate(s, signer.signature)
                    AdminKey.Signer.Missing -> say(getString(R.string.admin_no_key), offerKey = true)
                    AdminKey.Signer.Invalidated -> say(getString(R.string.admin_key_invalidated), offerKey = true)
                    AdminKey.Signer.Failed -> say(getString(R.string.admin_sign_failed))
                }
            }
        }
    }

    /**
     * Put up the system's fingerprint dialog, tied to a signature the key will make once and only after the
     * fingerprint is accepted. Cancelling it, or a finger it does not know, leaves the question as it was.
     */
    private fun authenticate(s: AdminRequest.Shown, locked: Signature) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return     // no such dialog, and no key, before Android 9
        val cancel = CancellationSignal()
        val builder = BiometricPrompt.Builder(this)
            .setTitle(getString(words(R.string.admin_prompt_title, R.string.grant_prompt_title)))
            .setSubtitle(getString(R.string.admin_prompt_subtitle, AdminRequest.reveal(s.host).take(60)))
            .setDescription(getString(words(R.string.admin_prompt_description, R.string.grant_prompt_description)))
            .setNegativeButton(getString(R.string.admin_prompt_cancel), mainExecutor) { _, _ ->
                if (prompt === cancel) {
                    prompt = null
                    if (!isDestroyed && mode == Mode.ASK) drawAsk()
                }
            }
        // A fingerprint (or another biometric Android rates as strong) and nothing else: not the phone's PIN.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            builder.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
        }
        // With face unlock, looking at the phone is not enough: the dialog's own Confirm has to be pressed.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) builder.setConfirmationRequired(true)

        val heard = object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                if (prompt !== cancel) return
                prompt = null
                if (isDestroyed || mode != Mode.ASK || shown !== s) return
                val unlocked = result.cryptoObject?.signature
                // The one place a signature is made: this request's text, with the fingerprint just given.
                val signature = if (unlocked == null) null else AdminKey.sign(unlocked, s.signed)
                if (signature == null) say(getString(R.string.admin_sign_failed)) else approve(s, signature)
            }

            override fun onAuthenticationError(errorCode: Int, errString: CharSequence?) {
                if (prompt !== cancel) return
                prompt = null
                if (isDestroyed || mode != Mode.ASK) return
                when (errorCode) {
                    // You backed out, or the dialog was taken down: the question simply stays.
                    BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED, BiometricPrompt.BIOMETRIC_ERROR_CANCELED -> drawAsk()
                    // Too many tries, no fingerprint set up, sensor trouble: Android's own words say which.
                    else -> say(errString?.toString()?.trim().orEmpty().ifEmpty { getString(R.string.admin_prompt_failed) })
                }
            }
        }
        prompt = cancel
        drawAsk()
        try {
            builder.build().authenticate(BiometricPrompt.CryptoObject(locked), cancel, mainExecutor, heard)
        } catch (e: RuntimeException) {
            prompt = null
            say(getString(R.string.admin_prompt_failed))
        }
    }

    private fun cancelPrompt() {
        val up = prompt ?: return
        prompt = null       // first, so the dialog's own report of being cancelled is not taken for news
        up.cancel()
    }

    private fun approve(s: AdminRequest.Shown, signature: String) {
        val p = pairing ?: return
        val mine = ++round
        dropHeld()
        mode = Mode.SENDING
        sending = getString(R.string.admin_sending)
        drawAsk()
        val app = applicationContext
        work {
            val reply = Link.post(app, p, "/api/elevate/approve", JSONObject().put("id", s.id).put("signature", signature))
            answer(mine) { approved(reply) }
        }
    }

    private fun approved(reply: Api.Reply) {
        when (reply.code) {
            200 -> took(reply)
            // The signature was good for nothing at the PC: this phone's key is not one it trusts.
            403 -> {
                notice = getString(R.string.admin_not_enrolled) + said(reply)
                noticeOffersKey = true
                resume()
            }
            // Not waiting any more: show what became of it.
            409 -> load()
            410 -> showExpired()
            401 -> problem(R.string.state_unpaired, getString(R.string.state_unpaired_message))
            0 -> {
                notice = getString(R.string.admin_approve_unsent)
                noticeOffersKey = false
                load()
            }
            else -> {
                notice = getString(R.string.admin_pc_error, reply.code) + said(reply)
                noticeOffersKey = false
                resume()
            }
        }
    }

    // ------------------------------------------------------------------ not allowing

    private fun deny() {
        val p = pairing ?: return
        if (mode != Mode.ASK && !(mode == Mode.PROBLEM && deniable)) return
        cancelPrompt()
        val mine = ++round
        dropHeld()
        mode = Mode.SENDING
        sending = getString(words(R.string.admin_denying, R.string.grant_denying))
        notice = null
        drawAsk()
        val app = applicationContext
        work {
            val reply = Link.post(app, p, "/api/elevate/deny", JSONObject().put("id", id))
            answer(mine) { denied(reply) }
        }
    }

    private fun denied(reply: Api.Reply) {
        when (reply.code) {
            200 -> showDenied()
            401 -> problem(R.string.state_unpaired, getString(R.string.state_unpaired_message))
            409 -> if (spoiled) problem(R.string.admin_unreadable_title, getString(R.string.admin_already)) else load()
            else -> {
                val words = if (reply.code == 0) getString(R.string.admin_deny_unsent)
                else getString(R.string.admin_pc_error, reply.code) + said(reply)
                if (shown == null) {
                    problem(R.string.admin_unreadable_title, words, canDeny = true)
                } else {
                    notice = words
                    noticeOffersKey = false
                    resume()
                }
            }
        }
    }

    companion object {
        private const val EXTRA_ID = "request"
        private const val WAIT_S = 20               // how long the PC may hold a call open (it allows up to 25)
        private const val RETRY_MS = 3000L
        private const val MIN_GAP_MS = 2000L        // between two such calls, whatever the PC does
        private const val MAX_OUTPUT = 20_000       // characters of a command's output shown; the note says when cut
        private const val LONG_LINES = 8
        private const val LONG_CHARS = 400

        /** The way in, for this app's own code only (the screen is not exported). The data keeps one intent per request. */
        fun intent(ctx: Context, id: String): Intent = Intent(ctx, AdminActivity::class.java)
            .setData(Uri.fromParts("dispatch-admin", id, null))
            .putExtra(EXTRA_ID, id)
    }
}
