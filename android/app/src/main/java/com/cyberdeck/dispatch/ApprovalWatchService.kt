package com.cyberdeck.dispatch

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit

/**
 * "Watch for approvals and answers": while the user has it turned on, asks the PC for /api/state every 15 seconds
 * and posts a notification when a dispatcher task starts waiting for approval, and when a task this phone sent has
 * ended while the app was not on screen (what the persona said about it). A notification only opens the app on that
 * task; approving or denying is done there, where the plan and the requested scope can be read first.
 *
 * A line one of the office agents addressed to the owner (an answer to what the owner said, or an idea put to
 * them) gets an alert too, while the app is not on screen. Tapping it opens the Office.
 *
 * A Windows program an agent asks to use, when the PC's dispatcher leaves that to you, gets an alert that opens
 * Agents, Desk, where you answer.
 *
 * An administrator command waiting for a fingerprint gets an alert of its own, on its own channel (so does a
 * request for control of the PC's desktop, which is allowed the same way). Tapping it opens
 * the consent screen (AdminActivity) for that request. It has no Allow button in the notification and never will:
 * the command has to be read on the consent screen, and allowed there with a fingerprint.
 *
 * It asks over whichever of the PC's routes is in use (Link) and says which in its ongoing notification. While it
 * runs, a change of the phone's network makes Link look for the route again.
 */
class ApprovalWatchService : Service() {
    private var poller: ScheduledExecutorService? = null
    private var shownStatus: String? = null
    private var shownRoute: String? = null

    /** The route changed: the ongoing notification names the new one. */
    private val routeListener = object : Link.Listener {
        override fun onRoute(route: Routes.Route?) {
            if (running) shownStatus?.let { status(it) }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        running = true
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CH_WATCH, getString(R.string.channel_watch), NotificationManager.IMPORTANCE_LOW).apply {
                description = getString(R.string.channel_watch_description)
                setShowBadge(false)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_APPROVALS, getString(R.string.channel_approvals), NotificationManager.IMPORTANCE_HIGH).apply {
                description = getString(R.string.channel_approvals_description)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_ANSWERS, getString(R.string.channel_answers), NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = getString(R.string.channel_answers_description)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_UPDATE, getString(R.string.channel_update), NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = getString(R.string.channel_update_description)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_ADMIN, getString(R.string.channel_admin), NotificationManager.IMPORTANCE_HIGH).apply {
                description = getString(R.string.channel_admin_description)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_OFFICE, getString(R.string.channel_office), NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = getString(R.string.channel_office_description)
            }
        )
        Link.attach(this, routeListener)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Android requires startForeground soon after startForegroundService, even if the service is about to stop.
        try {
            val first = ongoing(shownStatus ?: getString(R.string.watch_starting))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(ID_ONGOING, first, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(ID_ONGOING, first)
            }
        } catch (e: RuntimeException) {
            // Android refused a foreground start from the background; the watcher resumes when the app is next opened.
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent?.action == ACTION_STOP || !PairStore.watch(this) || PairStore.load(this) == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (poller == null) {
            poller = Executors.newSingleThreadScheduledExecutor().also {
                it.scheduleWithFixedDelay({ pollSafely() }, 0, POLL_SECONDS, TimeUnit.SECONDS)
            }
        }
        DispatchOfficeWidget.startLiveTicker(this)
        return START_STICKY
    }

    override fun onDestroy() {
        DispatchOfficeWidget.stopLiveTicker()
        poller?.shutdownNow()
        poller = null
        running = false
        Link.detach(routeListener)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
        super.onDestroy()
    }

    private fun pollSafely() {
        try {
            poll()
        } catch (e: Exception) {
            // One bad reply must not end the schedule; the next poll starts clean.
        }
    }

    private fun poll() {
        val pairing = PairStore.load(this)
        if (pairing == null || !PairStore.watch(this)) {
            stopSelf()
            return
        }
        val reply = Link.get(this, pairing, "/api/state", 10000)
        if (Thread.currentThread().isInterrupted) return
        when (reply.code) {
            200 -> {
                val state = reply.json() ?: return status(getString(R.string.watch_unreachable))
                review(state)
                answers(pairing, state)
                ownerLines(state)
                updateReview(state)
                DispatchOfficeWidget.refreshAll(this)
            }
            401 -> {
                // The device was revoked on the PC. Say so once and stop asking.
                PairStore.setWatch(this, false)
                getSystemService(NotificationManager::class.java).notify(
                    ID_REVOKED,
                    Notification.Builder(this, CH_APPROVALS)
                        .setSmallIcon(R.drawable.ic_stat_glob)
                        .setColor(getColor(R.color.accent))
                        .setContentTitle(getString(R.string.watch_revoked_title))
                        .setContentText(getString(R.string.watch_revoked_text))
                        .setStyle(Notification.BigTextStyle().bigText(getString(R.string.watch_revoked_text)))
                        .setContentIntent(openApp(null))
                        .setAutoCancel(true)
                        .build()
                )
                stopSelf()
            }
            else -> status(getString(R.string.watch_unreachable))
        }
    }

    /** Alert for each task that has started waiting since the last poll; withdraw alerts for tasks no longer waiting. */
    private fun review(state: JSONObject) {
        val admin = AdminRequest.waiting(state)     // null: an older PC, which has no admin requests
        val tasks = state.optJSONObject("dispatch")?.optJSONArray("tasks")
        val waiting = LinkedHashMap<String, JSONObject>()
        if (tasks != null) {
            for (i in 0 until tasks.length()) {
                val t = tasks.optJSONObject(i) ?: continue
                val id = t.optString("id")
                if (id.isEmpty() || t.optString("state") != "needs_approval") continue
                // A dispatcher task that is an admin command waits for a fingerprint, not for Approve on the page.
                // Its request is among the admin requests below, and one alert for it is enough.
                if (admin != null && text(t, "scope") == "admin") continue
                waiting[id] = t
            }
        }
        val nm = getSystemService(NotificationManager::class.java)
        val alerted = PairStore.alerted(this)
        for ((id, task) in waiting) {
            if (id !in alerted) nm.notify(id, ID_APPROVAL, approval(id, task))
        }
        for (id in alerted) {
            if (id !in waiting) nm.cancel(id, ID_APPROVAL)
        }
        if (alerted != waiting.keys) PairStore.setAlerted(this, waiting.keys)
        val admins = adminReview(admin)
        val asks = askReview(ProgramAsk.waiting(state))
        val tbPending = toolboxReview(state.optJSONObject("toolbox")?.optInt("pending") ?: 0)
        val parts = ArrayList<String>()
        if (waiting.isNotEmpty()) parts.add(resources.getQuantityString(R.plurals.watch_waiting, waiting.size, waiting.size))
        if (admins > 0) parts.add(resources.getQuantityString(R.plurals.watch_admin_waiting, admins, admins))
        if (asks > 0) parts.add(resources.getQuantityString(R.plurals.watch_ask_waiting, asks, asks))
        if (tbPending > 0) parts.add("$tbPending tool approval(s) in Toolbox")
        status(if (parts.isEmpty()) getString(R.string.watch_none) else parts.reduce { a, b -> getString(R.string.watch_both, a, b) })
    }

    private var lastToolboxPending = 0

    private fun toolboxReview(pending: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        if (pending > 0 && pending != lastToolboxPending) {
            val intent = Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .setAction(MainActivity.ACTION_OPEN_TOOLBOX)
            val open = PendingIntent.getActivity(this, 7, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val body = getString(R.string.toolbox_alert_text)
            val n = Notification.Builder(this, CH_APPROVALS)
                .setSmallIcon(R.drawable.ic_stat_glob)
                .setColor(getColor(R.color.accent))
                .setContentTitle(getString(R.string.toolbox_alert_title))
                .setContentText(body)
                .setStyle(Notification.BigTextStyle().bigText(body))
                .setCategory(Notification.CATEGORY_REMINDER)
                .setContentIntent(open)
                .setAutoCancel(true)
                .setTimeoutAfter(ADMIN_ALERT_MS)
                .build()
            nm.notify("toolbox", ID_ASK + 1, n)
        } else if (pending == 0 && lastToolboxPending > 0) {
            nm.cancel("toolbox", ID_ASK + 1)
        }
        lastToolboxPending = pending
        return pending
    }

    /**
     * Alert for each program an agent has started asking for since the last poll; withdraw alerts for requests no
     * longer waiting (answered, or the five minutes ran out). -> how many are waiting.
     */
    private fun askReview(waiting: Set<String>?): Int {
        if (waiting == null) return 0
        val nm = getSystemService(NotificationManager::class.java)
        val alerted = PairStore.askAlerted(this)
        for (id in waiting) {
            if (id !in alerted) nm.notify(id, ID_ASK, askAlert())
        }
        for (id in alerted) {
            if (id !in waiting) nm.cancel(id, ID_ASK)
        }
        if (alerted != waiting) PairStore.setAskAlerted(this, waiting)
        return waiting.size
    }

    /** Says that a program is asked for and opens Agents, Desk. Which one, and the answer, are there, never here. */
    private fun askAlert(): Notification {
        val intent = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .setAction(MainActivity.ACTION_OPEN_DESK)
        val open = PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val body = getString(R.string.ask_alert_text)
        return Notification.Builder(this, CH_APPROVALS)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(getString(R.string.ask_alert_title))
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setAutoCancel(true)
            // A request waits five minutes; no answer is a no. The alert goes by itself soon after.
            .setTimeoutAfter(ADMIN_ALERT_MS)
            .build()
    }

    /**
     * Alert for each admin request that has started waiting for a fingerprint since the last poll; withdraw alerts
     * for requests no longer waiting (allowed, refused or expired). -> how many are waiting.
     */
    private fun adminReview(waiting: Set<String>?): Int {
        if (waiting == null) return 0
        val nm = getSystemService(NotificationManager::class.java)
        val alerted = PairStore.adminAlerted(this)
        for (id in waiting) {
            if (id !in alerted) nm.notify(id, ID_ADMIN, adminAlert(id))
        }
        for (id in alerted) {
            if (id !in waiting) nm.cancel(id, ID_ADMIN)
        }
        if (alerted != waiting) PairStore.setAdminAlerted(this, waiting)
        return waiting.size
    }

    /**
     * One alert for each newer build the PC offers (its version is part of the state just read). The alert only opens
     * the update screen; a build that is withdrawn, or installed, takes its alert away.
     */
    private fun updateReview(state: JSONObject) {
        val offered = Update.offeredCode(state)
        val nm = getSystemService(NotificationManager::class.java)
        if (offered <= Update.installedCode(this)) {
            nm.cancel(ID_UPDATE)
            return
        }
        if (offered <= PairStore.updateAlerted(this)) return
        PairStore.setUpdateAlerted(this, offered)
        val name = Update.offeredName(state)
        val open = PendingIntent.getActivity(
            this, 0, UpdateActivity.intent(this).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        nm.notify(
            ID_UPDATE,
            Notification.Builder(this, CH_UPDATE)
                .setSmallIcon(R.drawable.ic_stat_glob)
                .setColor(getColor(R.color.accent))
                .setContentTitle(
                    if (name.isEmpty()) getString(R.string.update_alert_title_plain) else getString(R.string.update_alert_title, name)
                )
                .setContentText(getString(R.string.update_alert_text))
                .setStyle(Notification.BigTextStyle().bigText(getString(R.string.update_alert_text)))
                .setContentIntent(open)
                .setAutoCancel(true)
                .build()
        )
    }

    /**
     * The alert says only that something is waiting. The command itself is shown on the consent screen, read from
     * the text that would be signed; here there is nothing to act on but the tap that opens that screen.
     */
    private fun adminAlert(id: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, AdminActivity.intent(this, id).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return Notification.Builder(this, CH_ADMIN)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(getString(R.string.admin_alert_title))
            .setContentText(getString(R.string.admin_alert_text))
            .setStyle(Notification.BigTextStyle().bigText(getString(R.string.admin_alert_text)))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setAutoCancel(true)
            // A request lives five minutes. Should the watcher be stopped before it can withdraw the alert, the
            // alert goes by itself soon after.
            .setTimeoutAfter(ADMIN_ALERT_MS)
            .build()
    }

    /**
     * Tell the user what the persona said about each task of this phone's that ended since the last poll. Nothing is
     * shown while the app is on screen: the page says it there.
     */
    private fun answers(pairing: Pairing, state: JSONObject) {
        Persona.name(state)?.let { if (it != PairStore.personaName(this)) PairStore.setPersonaName(this, it) }
        val me = Persona.me(state)
        if (me.isEmpty()) return
        val known = PairStore.ended(this)
        val (fresh, now) = Persona.ended(state.optJSONObject("dispatch")?.optJSONArray("tasks"), me, known)
        if (now != known) PairStore.setEnded(this, now)
        if (MainActivity.visible) return
        val nm = getSystemService(NotificationManager::class.java)
        for (ended in fresh.take(MAX_ANSWERS)) {
            val reply = Link.get(this, pairing, "/api/dispatch/task?id=" + Uri.encode(ended.id), 8000)
            if (Thread.currentThread().isInterrupted) return
            val task = (if (reply.code == 200) reply.json() else null) ?: continue
            nm.notify(ended.id, ID_ANSWER, answer(ended, task))
        }
    }

    /**
     * Tell the user what an agent said to them since the last poll. Nothing is shown while the app is on screen
     * (the Office page shows it there), nor on the watcher's first look, nor for a PC that does not list such lines.
     */
    private fun ownerLines(state: JSONObject) {
        val lines = OfficeChat.toOwner(state) ?: return
        val seen = PairStore.ownerLineSeen(this)
        val (fresh, now) = OfficeChat.fresh(lines, seen)
        if (seen == null || now > seen) PairStore.setOwnerLineSeen(this, now)
        if (MainActivity.visible || fresh.isEmpty()) return
        val nm = getSystemService(NotificationManager::class.java)
        for (line in fresh.takeLast(MAX_OWNER_LINES)) nm.notify(line.id, ID_OFFICE, ownerLine(line))
    }

    private fun ownerLine(line: OfficeChat.Line): Notification {
        val intent = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .setAction(MainActivity.ACTION_OPEN_OFFICE)
        val open = PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Builder(this, CH_OFFICE)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(line.from.ifEmpty { getString(R.string.office_line_title_plain) })
            .setContentText(line.text)
            .setStyle(Notification.BigTextStyle().bigText(line.text))
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setWhen((line.at * 1000).toLong())
            .setShowWhen(true)
            .build()
    }

    private fun answer(ended: Persona.Ended, task: JSONObject): Notification {
        val name = PairStore.personaName(this) ?: getString(R.string.persona_default)
        val body = if (ended.failed) {
            getString(R.string.answer_failed, Persona.failure(task).ifEmpty { getString(R.string.answer_failed_plain) })
        } else {
            Persona.spoken(task).ifEmpty { getString(R.string.answer_done_plain) }
        }
        val style = Notification.BigTextStyle().bigText(body)
        val asked = text(task, "text")
        if (asked.isNotEmpty()) style.setSummaryText(asked.take(60))
        val b = Notification.Builder(this, CH_ANSWERS)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(name)
            .setContentText(body)
            .setStyle(style)
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setContentIntent(openApp(ended.id))
            .setAutoCancel(true)
        val at = task.optDouble("ended", 0.0)
        if (at > 0) b.setWhen((at * 1000).toLong()).setShowWhen(true)
        return b.build()
    }

    private fun approval(id: String, task: JSONObject): Notification {
        val text = task.optString("text").trim().ifEmpty { getString(R.string.approval_untitled) }
        val scope = text(task, "scope")
        val target = text(task, "target")
        val detail = if (scope.isNotEmpty() && target.isNotEmpty()) getString(R.string.approval_text, scope, target)
        else getString(R.string.approval_text_plain)
        val b = Notification.Builder(this, CH_APPROVALS)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(text.take(200))
            .setContentText(detail)
            .setStyle(Notification.BigTextStyle().bigText(detail))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setContentIntent(openApp(id))
            .setAutoCancel(true)
        val updated = task.optDouble("updated", 0.0)
        if (updated > 0) b.setWhen((updated * 1000).toLong()).setShowWhen(true)
        return b.build()
    }

    /** JSON null arrives from optString as the word "null"; treat it as absent. */
    private fun text(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key).trim()

    /** Called from the poller and, when the route changes, from the main thread. */
    @Synchronized
    private fun status(text: String) {
        val over = routeLabel()
        if (text == shownStatus && over == shownRoute) return
        shownStatus = text
        shownRoute = over
        getSystemService(NotificationManager::class.java).notify(ID_ONGOING, ongoing(text))
    }

    /** "Home Wi-Fi", "Tailscale" or "Your website"; null for a PC with a single address, which is shown as before. */
    private fun routeLabel(): String? = Link.shown()?.let { Link.label(this, it.kind) }

    private fun ongoing(text: String): Notification =
        Notification.Builder(this, CH_WATCH)
            .setSmallIcon(R.drawable.ic_stat_glob)
            .setColor(getColor(R.color.accent))
            .setContentTitle(getString(R.string.watch_title))
            .setContentText(text)
            // The small line beside the app's name: which way the PC is being reached.
            .setSubText(routeLabel())
            .setContentIntent(openApp(null))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .build()

    /** Opens the app; with a task id, on that task. The data URI keeps one PendingIntent per task. */
    private fun openApp(taskId: String?): PendingIntent {
        val intent = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        if (taskId != null) {
            intent.action = MainActivity.ACTION_OPEN_TASK
            intent.data = Uri.fromParts("dispatch-task", taskId, null)
            intent.putExtra(MainActivity.EXTRA_TASK, taskId)
        }
        return PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    companion object {
        private const val POLL_SECONDS = 15L
        private const val CH_WATCH = "watch"
        private const val CH_APPROVALS = "approvals"
        private const val CH_ANSWERS = "answers"
        private const val ID_ONGOING = 1
        private const val ID_APPROVAL = 2
        private const val ID_REVOKED = 3
        private const val ID_ANSWER = 4
        private const val ID_ADMIN = 5
        private const val CH_ADMIN = "admin"
        private const val ID_UPDATE = 6
        private const val ID_ASK = 7
        private const val CH_UPDATE = "update"
        private const val ID_OFFICE = 9             // 8 is the Toolbox alert (ID_ASK + 1)
        private const val CH_OFFICE = "office"
        private const val MAX_OWNER_LINES = 3       // per poll; the rest are in the Office
        private const val ADMIN_ALERT_MS = 6 * 60_000L
        private const val MAX_ANSWERS = 3      // per poll; anything more is in the app
        private const val ACTION_STOP = "com.cyberdeck.dispatch.STOP_WATCH"

        @Volatile
        private var running = false

        /** The app is on screen: its page shows the answers, so their notifications have done their job. */
        fun clearAnswers(ctx: Context) {
            try {
                val nm = ctx.getSystemService(NotificationManager::class.java)
                for (n in nm.activeNotifications) if (n.id == ID_ANSWER || n.id == ID_OFFICE) nm.cancel(n.tag, n.id)
            } catch (e: RuntimeException) {
                // Nothing to clear, or Android would not say: either way there is nothing to do about it.
            }
        }

        /** Start watching. The caller has already stored the user's choice with PairStore.setWatch(true). */
        fun start(ctx: Context): Boolean = try {
            ctx.startForegroundService(Intent(ctx, ApprovalWatchService::class.java))
            true
        } catch (e: RuntimeException) {
            false
        }

        /**
         * Stop watching. The caller has already stored PairStore.setWatch(false). A running service is asked to stop
         * itself rather than being stopped from outside, because Android crashes an app whose service is stopped
         * between startForegroundService and its startForeground call.
         */
        fun stop(ctx: Context) {
            if (!running) return
            val intent = Intent(ctx, ApprovalWatchService::class.java).setAction(ACTION_STOP)
            try {
                ctx.startService(intent)
            } catch (e: RuntimeException) {
                ctx.stopService(intent)
            }
        }
    }
}
