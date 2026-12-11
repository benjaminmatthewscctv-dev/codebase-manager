package com.cyberdeck.dispatch

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.view.View
import android.widget.RemoteViews
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/**
 * Live Visual Home-Screen Agent Office Widget.
 * Renders a 2D visual representation of the Office space (desks, huddle table, lounge, custom items,
 * and the 4 agents moving around with live speech bubbles) plus a configurable live chat feed
 * at the bottom (default) or top showing what the agents are talking about.
 */
class DispatchOfficeWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        if (appWidgetIds.isEmpty()) return
        val pending = goAsync()
        io.execute {
            try {
                updateWidgetsSync(context.applicationContext, appWidgetManager, appWidgetIds)
            } finally {
                pending.finish()
            }
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        super.onReceive(context, intent)
        if (intent.action == ACTION_REFRESH) {
            val mgr = AppWidgetManager.getInstance(context)
            val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
            val ids = if (id != AppWidgetManager.INVALID_APPWIDGET_ID) intArrayOf(id)
            else mgr.getAppWidgetIds(ComponentName(context, DispatchOfficeWidget::class.java))
            if (ids.isEmpty()) return
            val pending = goAsync()
            io.execute {
                try {
                    updateWidgetsSync(context.applicationContext, mgr, ids)
                } finally {
                    pending.finish()
                }
            }
        }
    }

    override fun onDeleted(context: Context, appWidgetIds: IntArray) {
        for (id in appWidgetIds) deleteConfig(context, id)
        super.onDeleted(context, appWidgetIds)
    }

    companion object {
        const val ACTION_REFRESH = "com.cyberdeck.dispatch.WIDGET_REFRESH"
        const val MODE_AGENT = "agent"
        const val MODE_DISPATCHER = "dispatcher"
        const val MODE_OFF = "off"
        const val POS_BOTTOM = "bottom"
        const val POS_TOP = "top"

        private const val PREFS = "dispatch_widgets"

        private val io = Executors.newSingleThreadExecutor { r ->
            Thread(r, "dispatch-widget").apply { isDaemon = true }
        }
        private val tickerPool: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor { r ->
            Thread(r, "dispatch-widget-live").apply { isDaemon = true }
        }
        @Volatile private var liveTask: ScheduledFuture<*>? = null
        @Volatile private var cachedOffice: JSONObject? = null
        @Volatile private var cachedNote: String? = null
        @Volatile private var lastFetchMs: Long = 0L
        @Volatile private var fetchInFlight: Boolean = false
        private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

        /** Start a down-to-the-second (1.5s) live widget ticker while the phone screen is awake. */
        fun startLiveTicker(context: Context) {
            val app = context.applicationContext
            synchronized(this) {
                if (liveTask != null && !liveTask!!.isCancelled) return
                liveTask = tickerPool.scheduleWithFixedDelay({
                    try {
                        liveTick(app)
                    } catch (_: Exception) {
                    }
                }, 0L, 1500L, TimeUnit.MILLISECONDS)
            }
        }

        fun stopLiveTicker() {
            synchronized(this) {
                liveTask?.cancel(false)
                liveTask = null
            }
        }

        private fun isScreenOn(context: Context): Boolean {
            val pm = context.getSystemService(PowerManager::class.java) ?: return true
            return pm.isInteractive
        }

        private fun liveTick(app: Context) {
            if (!isScreenOn(app)) return
            val mgr = AppWidgetManager.getInstance(app)
            val ids = mgr.getAppWidgetIds(ComponentName(app, DispatchOfficeWidget::class.java))
            if (ids.isEmpty()) return

            val nowMs = System.currentTimeMillis()
            // Refresh live JSON from PC every ~3 seconds in background
            if (!fetchInFlight && (nowMs - lastFetchMs >= 3000L || cachedOffice == null)) {
                fetchInFlight = true
                io.execute {
                    try {
                        fetchOfficeToCache(app)
                    } finally {
                        fetchInFlight = false
                    }
                }
            }
            // Push smooth per-second visual frame immediately using latest cached office state
            val office = cachedOffice
            val note = cachedNote
            val bmp = OfficeWidgetRenderer.render(office, nowMs)
            for (id in ids) {
                mgr.updateAppWidget(id, buildViews(app, id, office, note, bmp, nowMs))
            }
        }

        private fun fetchOfficeToCache(context: Context) {
            val pairing = PairStore.load(context)
            if (pairing == null) {
                cachedOffice = null
                cachedNote = "Pair Dispatch with your PC to see the live Agent Office."
                lastFetchMs = System.currentTimeMillis()
                return
            }
            try {
                val reply = Link.get(context, pairing, "/api/office", timeoutMs = 4500)
                if (reply.code in 200..299) {
                    cachedOffice = reply.json()
                    cachedNote = null
                } else if (reply.code == 0) {
                    cachedNote = "PC offline · tap ↻ to sync live office."
                } else {
                    cachedNote = "PC replied ${reply.code} · tap to open."
                }
            } catch (_: Exception) {
                cachedNote = "PC offline · tap ↻ to sync live office."
            }
            lastFetchMs = System.currentTimeMillis()
        }

        fun saveConfig(context: Context, appWidgetId: Int, mode: String, pos: String) {
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("mode_$appWidgetId", mode)
                .putString("pos_$appWidgetId", pos)
                .apply()
        }

        fun loadMode(context: Context, appWidgetId: Int): String =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getString("mode_$appWidgetId", MODE_AGENT) ?: MODE_AGENT

        fun loadPos(context: Context, appWidgetId: Int): String =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getString("pos_$appWidgetId", POS_BOTTOM) ?: POS_BOTTOM

        fun deleteConfig(context: Context, appWidgetId: Int) {
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .remove("mode_$appWidgetId")
                .remove("pos_$appWidgetId")
                .apply()
        }

        fun updateOne(context: Context, appWidgetId: Int) {
            val app = context.applicationContext
            val mgr = AppWidgetManager.getInstance(app)
            // Render immediately so widget appears right away, then sync live state
            mgr.updateAppWidget(appWidgetId, buildViews(app, appWidgetId, null, "Syncing live office…"))
            io.execute {
                updateWidgetsSync(app, mgr, intArrayOf(appWidgetId))
            }
        }

        fun refreshAll(context: Context) {
            val app = context.applicationContext
            val mgr = AppWidgetManager.getInstance(app)
            val ids = mgr.getAppWidgetIds(ComponentName(app, DispatchOfficeWidget::class.java))
            if (ids.isEmpty()) return
            io.execute {
                updateWidgetsSync(app, mgr, ids)
            }
        }

        private fun updateWidgetsSync(context: Context, mgr: AppWidgetManager, ids: IntArray) {
            fetchOfficeToCache(context)
            val nowMs = System.currentTimeMillis()
            val officeJson = cachedOffice
            val statusNote = cachedNote
            val roomBitmap = OfficeWidgetRenderer.render(officeJson, nowMs)
            for (id in ids) {
                val views = buildViews(context, id, officeJson, statusNote, roomBitmap, nowMs)
                mgr.updateAppWidget(id, views)
            }
        }

        private fun buildViews(
            context: Context,
            appWidgetId: Int,
            office: JSONObject?,
            fallbackNote: String?,
            preRenderedBmp: android.graphics.Bitmap? = null,
            nowMs: Long = System.currentTimeMillis(),
        ): RemoteViews {
            val views = RemoteViews(context.packageName, R.layout.widget_office)
            val mode = loadMode(context, appWidgetId)
            val pos = loadPos(context, appWidgetId)

            // Render the visual 2D Office space
            val bmp = preRenderedBmp ?: OfficeWidgetRenderer.render(office)
            views.setImageViewBitmap(R.id.w_office_canvas, bmp)

            // Configure optional Top / Bottom live chatbox
            val showTop = mode != MODE_OFF && pos == POS_TOP
            val showBottom = mode != MODE_OFF && pos != POS_TOP
            views.setViewVisibility(R.id.w_chat_top, if (showTop) View.VISIBLE else View.GONE)
            views.setViewVisibility(R.id.w_chat_bottom, if (showBottom) View.VISIBLE else View.GONE)

            val chatHint = if (mode == MODE_DISPATCHER) "❯ Ask Qwen 4 Dispatcher…" else "💬 Reply to Office Agents…"
            val chatAction = if (mode == MODE_DISPATCHER) MainActivity.ACTION_WIDGET_CHAT_DISPATCH else MainActivity.ACTION_WIDGET_CHAT_AGENT

            views.setTextViewText(R.id.w_chat_top_text, chatHint)
            views.setTextViewText(R.id.w_chat_bottom_text, chatHint)

            // Live conversation feed lines for the chatbox
            val feedText = buildLiveFeedText(office, fallbackNote)
            views.setTextViewText(R.id.w_chat_top_feed, feedText)
            views.setTextViewText(R.id.w_chat_bottom_feed, feedText)

            // Header title & live active badge
            val layoutName = office?.optJSONObject("lounge")?.optJSONObject("layout")?.optString("name")?.ifBlank { null }
            views.setTextViewText(R.id.w_title, if (layoutName != null) "❯ OFFICE · $layoutName" else "❯ AGENT OFFICE")

            if (office != null) {
                val slots = office.optJSONArray("slots") ?: JSONArray()
                var activeCount = 0
                for (i in 0 until slots.length().coerceAtMost(4)) {
                    val st = slots.optJSONObject(i)?.optString("state")?.lowercase().orEmpty()
                    if (st == "running" || st == "working" || st == "planning" || st == "approval") activeCount++
                }
                val wild = office.optJSONObject("lounge")?.optBoolean("tomagyattchi", false) == true
                val clock = synchronized(timeFmt) { timeFmt.format(Date(nowMs)) }
                val badge = when {
                    activeCount > 0 -> "🟢 $activeCount/4 · $clock"
                    wild -> "🔥 Wild · $clock"
                    else -> "● LIVE $clock"
                }
                views.setTextViewText(R.id.w_badge, badge)
            } else {
                views.setTextViewText(R.id.w_badge, "Offline")
            }

            // PendingIntents
            val openOfficePi = activityPendingIntent(
                context,
                appWidgetId * 10 + 1,
                Intent(context, MainActivity::class.java).apply {
                    action = MainActivity.ACTION_OPEN_OFFICE
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                }
            )
            views.setOnClickPendingIntent(R.id.w_header, openOfficePi)
            views.setOnClickPendingIntent(R.id.w_office_canvas, openOfficePi)

            val refreshPi = PendingIntent.getBroadcast(
                context,
                appWidgetId * 10 + 2,
                Intent(context, DispatchOfficeWidget::class.java).apply {
                    action = ACTION_REFRESH
                    putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId)
                },
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            views.setOnClickPendingIntent(R.id.w_refresh, refreshPi)

            val configPi = activityPendingIntent(
                context,
                appWidgetId * 10 + 3,
                Intent(context, WidgetConfigActivity::class.java).apply {
                    putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
            )
            views.setOnClickPendingIntent(R.id.w_config, configPi)

            val chatPi = activityPendingIntent(
                context,
                appWidgetId * 10 + 4,
                Intent(context, MainActivity::class.java).apply {
                    action = chatAction
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                }
            )
            views.setOnClickPendingIntent(R.id.w_chat_top_text, chatPi)
            views.setOnClickPendingIntent(R.id.w_chat_bottom_text, chatPi)
            views.setOnClickPendingIntent(R.id.w_chat_top_feed, chatPi)
            views.setOnClickPendingIntent(R.id.w_chat_bottom_feed, chatPi)

            val voicePi = activityPendingIntent(
                context,
                appWidgetId * 10 + 5,
                Intent(context, MainActivity::class.java).apply {
                    action = MainActivity.ACTION_WIDGET_VOICE
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                }
            )
            views.setOnClickPendingIntent(R.id.w_chat_top_mic, voicePi)
            views.setOnClickPendingIntent(R.id.w_chat_bottom_mic, voicePi)

            return views
        }

        private fun buildLiveFeedText(office: JSONObject?, fallbackNote: String?): String {
            if (office == null) return fallbackNote ?: "Tap ↻ to sync live office chat."
            val comms = office.optJSONArray("comms")
            val lines = ArrayList<String>(3)
            if (comms != null) {
                // comms is newest-first; grab the 2 newest readable lines and show chronological
                for (i in 0 until comms.length()) {
                    val m = comms.optJSONObject(i) ?: continue
                    val body = m.optString("text").replace(Regex("\\s+"), " ").trim()
                    if (body.isEmpty()) continue
                    val from = m.optString("from").trim().ifEmpty { "Agent" }
                    val to = m.optString("to").trim()
                    val prefix = if (to.isNotEmpty() && !to.equals("Office", ignoreCase = true)) "$from→$to" else from
                    val shortBody = if (body.length > 78) body.take(77).trimEnd() + "…" else body
                    lines.add("$prefix: $shortBody")
                    if (lines.size >= 2) break
                }
            }
            if (lines.isNotEmpty()) {
                return lines.reversed().joinToString("\n")
            }
            val mission = office.optJSONObject("lounge")?.optString("mission")?.trim().orEmpty()
            return if (mission.isNotEmpty()) "🎯 Mission: $mission" else "Agents are hanging out in the Office. Tap to chat!"
        }

        private fun activityPendingIntent(context: Context, requestCode: Int, intent: Intent): PendingIntent =
            PendingIntent.getActivity(
                context,
                requestCode,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
    }
}
