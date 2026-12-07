package com.cyberdeck.dispatch

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.view.View
import android.widget.RemoteViews
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/**
 * Customizable Android Home-Screen Agent Office Widget.
 * Displays live status of the 4 Office agents (Atlas, Nova, Koda, Vega), latest comms/mission,
 * and an optional top or bottom chatbox for either Office Agents or Qwen 4 Dispatcher (+ voice mic).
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
        private val DEFAULT_NAMES = arrayOf("Atlas", "Nova", "Koda", "Vega")
        private val NAME_IDS = intArrayOf(R.id.w_a1_name, R.id.w_a2_name, R.id.w_a3_name, R.id.w_a4_name)
        private val SUB_IDS = intArrayOf(R.id.w_a1_sub, R.id.w_a2_sub, R.id.w_a3_sub, R.id.w_a4_sub)

        private val io = Executors.newSingleThreadExecutor { r ->
            Thread(r, "dispatch-widget").apply { isDaemon = true }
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
            // Render immediately with current config so widget appears right away
            mgr.updateAppWidget(appWidgetId, buildViews(app, appWidgetId, null, "Syncing office…"))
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
            val pairing = PairStore.load(context)
            var officeJson: JSONObject? = null
            var statusNote: String? = null
            if (pairing == null) {
                statusNote = "Pair Dispatch with your PC to view live office"
            } else {
                try {
                    val reply = Link.get(context, pairing, "/api/office", timeoutMs = 6000)
                    if (reply.code in 200..299) {
                        officeJson = reply.json()
                    } else if (reply.code == 0) {
                        statusNote = "PC offline · tap ↻ to retry"
                    } else {
                        statusNote = "PC replied ${reply.code} · tap to open"
                    }
                } catch (_: Exception) {
                    statusNote = "PC offline · tap ↻ to retry"
                }
            }
            for (id in ids) {
                val views = buildViews(context, id, officeJson, statusNote)
                mgr.updateAppWidget(id, views)
            }
        }

        private fun buildViews(
            context: Context,
            appWidgetId: Int,
            office: JSONObject?,
            fallbackNote: String?,
        ): RemoteViews {
            val views = RemoteViews(context.packageName, R.layout.widget_office)
            val mode = loadMode(context, appWidgetId)
            val pos = loadPos(context, appWidgetId)

            // Configure optional Top / Bottom chatbox
            val showTop = mode != MODE_OFF && pos == POS_TOP
            val showBottom = mode != MODE_OFF && pos != POS_TOP
            views.setViewVisibility(R.id.w_chat_top, if (showTop) View.VISIBLE else View.GONE)
            views.setViewVisibility(R.id.w_chat_bottom, if (showBottom) View.VISIBLE else View.GONE)

            val chatHint = if (mode == MODE_DISPATCHER) "❯ Ask Qwen 4 Dispatcher…" else "💬 Chat with Office Agents…"
            val chatAction = if (mode == MODE_DISPATCHER) MainActivity.ACTION_WIDGET_CHAT_DISPATCH else MainActivity.ACTION_WIDGET_CHAT_AGENT

            views.setTextViewText(R.id.w_chat_top_text, chatHint)
            views.setTextViewText(R.id.w_chat_bottom_text, chatHint)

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
            views.setOnClickPendingIntent(R.id.w_office_grid, openOfficePi)
            views.setOnClickPendingIntent(R.id.w_latest, openOfficePi)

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

            // Populate Office data
            if (office != null) {
                val slots = office.optJSONArray("slots") ?: JSONArray()
                val lounge = office.optJSONObject("lounge")
                val pets = lounge?.optJSONObject("pets")
                var activeCount = 0

                for (i in 0 until 4) {
                    val slot = if (i < slots.length()) slots.optJSONObject(i) else null
                    val name = slot?.optString("name")?.ifBlank { DEFAULT_NAMES[i] } ?: DEFAULT_NAMES[i]
                    val state = slot?.optString("state")?.lowercase().orEmpty()
                    val isBusy = state == "working" || state == "running" || state == "busy" || state == "thinking"
                    if (isBusy) activeCount++

                    val dot = if (isBusy) "🟢" else "●"
                    views.setTextViewText(NAME_IDS[i], "$dot $name")

                    val taskLabel = slot?.optString("task")?.ifBlank { null }
                        ?: slot?.optString("detail")?.ifBlank { null }
                        ?: slot?.optString("activity")?.ifBlank { null }
                    val petMood = pets?.optJSONObject(name)?.optString("mood")?.ifBlank { null }
                    val sub = when {
                        isBusy && !taskLabel.isNullOrBlank() -> taskLabel
                        isBusy -> "Working on task…"
                        !taskLabel.isNullOrBlank() -> taskLabel
                        !petMood.isNullOrBlank() -> "Lounge · $petMood"
                        else -> "Idle in lounge"
                    }
                    views.setTextViewText(SUB_IDS[i], sub)
                }

                views.setTextViewText(R.id.w_badge, "$activeCount/4 active")

                // Latest message or idle mission
                val mission = lounge?.optString("idle_mission")?.trim().orEmpty()
                    .ifEmpty { lounge?.optString("mission")?.trim().orEmpty() }
                val msgs = lounge?.optJSONArray("messages") ?: office.optJSONArray("messages")
                val lastMsg = if (msgs != null && msgs.length() > 0) {
                    val m = msgs.optJSONObject(msgs.length() - 1)
                    val who = m?.optString("from")?.ifBlank { m.optString("agent") }.orEmpty()
                    val body = m?.optString("text")?.ifBlank { m.optString("body") }.orEmpty().trim()
                    if (body.isNotEmpty()) {
                        if (who.isNotEmpty()) "$who: $body" else body
                    } else ""
                } else ""

                val latestLine = when {
                    lastMsg.isNotEmpty() -> lastMsg
                    mission.isNotEmpty() -> "🎯 Mission: $mission"
                    else -> "Tap to open Agent Office"
                }
                views.setTextViewText(R.id.w_latest, latestLine)
            } else {
                for (i in 0 until 4) {
                    views.setTextViewText(NAME_IDS[i], "● ${DEFAULT_NAMES[i]}")
                    views.setTextViewText(SUB_IDS[i], "Tap to connect")
                }
                views.setTextViewText(R.id.w_badge, "Offline")
                views.setTextViewText(R.id.w_latest, fallbackNote ?: "Tap to open Agent Office")
            }

            return views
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
