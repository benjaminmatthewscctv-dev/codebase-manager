package com.cyberdeck.dispatch

import android.app.Activity
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.RadioGroup

/**
 * Configuration screen for the Agent Office home-screen widget.
 * Lets the user choose Chatbox Mode (Agent Office Chatbox, Dispatcher Chatbox, or Office View Only)
 * and Chatbox Placement (Bottom or Top of the widget).
 */
class WidgetConfigActivity : Activity() {
    private var appWidgetId = AppWidgetManager.INVALID_APPWIDGET_ID

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setResult(RESULT_CANCELED)

        appWidgetId = intent?.extras?.getInt(
            AppWidgetManager.EXTRA_APPWIDGET_ID,
            AppWidgetManager.INVALID_APPWIDGET_ID
        ) ?: AppWidgetManager.INVALID_APPWIDGET_ID

        if (appWidgetId == AppWidgetManager.INVALID_APPWIDGET_ID) {
            finish()
            return
        }

        setContentView(R.layout.activity_widget_config)

        val modeGroup = findViewById<RadioGroup>(R.id.wc_mode)
        val posGroup = findViewById<RadioGroup>(R.id.wc_pos)

        when (DispatchOfficeWidget.loadMode(this, appWidgetId)) {
            DispatchOfficeWidget.MODE_DISPATCHER -> modeGroup.check(R.id.wc_mode_dispatcher)
            DispatchOfficeWidget.MODE_OFF -> modeGroup.check(R.id.wc_mode_off)
            else -> modeGroup.check(R.id.wc_mode_agent)
        }
        when (DispatchOfficeWidget.loadPos(this, appWidgetId)) {
            DispatchOfficeWidget.POS_TOP -> posGroup.check(R.id.wc_pos_top)
            else -> posGroup.check(R.id.wc_pos_bottom)
        }

        findViewById<Button>(R.id.wc_save).setOnClickListener {
            val mode = when (modeGroup.checkedRadioButtonId) {
                R.id.wc_mode_dispatcher -> DispatchOfficeWidget.MODE_DISPATCHER
                R.id.wc_mode_off -> DispatchOfficeWidget.MODE_OFF
                else -> DispatchOfficeWidget.MODE_AGENT
            }
            val pos = when (posGroup.checkedRadioButtonId) {
                R.id.wc_pos_top -> DispatchOfficeWidget.POS_TOP
                else -> DispatchOfficeWidget.POS_BOTTOM
            }
            DispatchOfficeWidget.saveConfig(this, appWidgetId, mode, pos)
            DispatchOfficeWidget.updateOne(this, appWidgetId)

            setResult(
                RESULT_OK,
                Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId)
            )
            finish()
        }
    }
}
