package com.cyberdeck.dispatch

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.cos
import kotlin.math.sin

/**
 * Renders a crisp 2D top-down visual representation of the Agent Office room onto a Bitmap
 * for the Android home-screen AppWidget: themed studio floor/walls, panoramic sky windows,
 * 4 desks, huddle table, whiteboard, lounge, custom items, and the 4 agents moving around
 * with live status halos and speech bubbles.
 */
object OfficeWidgetRenderer {
    private const val W = 720
    private const val H = 400

    private val AGENT_NAMES = arrayOf("Atlas", "Nova", "Koda", "Vega")
    private val AGENT_COLORS = intArrayOf(
        0xFF58A6FF.toInt(), // Atlas - cyan/blue
        0xFFA371F7.toInt(), // Nova  - purple
        0xFF3FB950.toInt(), // Koda  - emerald
        0xFFD97757.toInt(), // Vega  - warm coral
    )
    private val DEFAULT_DESKS = arrayOf(
        floatArrayOf(0.24f, 0.29f),
        floatArrayOf(0.72f, 0.29f),
        floatArrayOf(0.24f, 0.74f),
        floatArrayOf(0.72f, 0.74f),
    )

    fun render(office: JSONObject?, nowMs: Long = System.currentTimeMillis()): Bitmap {
        val bmp = Bitmap.createBitmap(W, H, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val p = Paint(Paint.ANTI_ALIAS_FLAG)

        val lounge = office?.optJSONObject("lounge")
        val layout = lounge?.optJSONObject("layout")
        val style = layout?.optJSONObject("style")

        val floorCol = parseHex(style?.optString("floor_color"), 0xFF2B231D.toInt())
        val wallCol = parseHex(style?.optString("wall_color"), 0xFF1C222E.toInt())
        val woodCol = parseHex(style?.optString("wood_color"), 0xFF5C402C.toInt())
        val accentCol = parseHex(style?.optString("accent_color"), 0xFFD97757.toInt())
        val tod = style?.optString("time_of_day")?.lowercase() ?: "day"
        val winCount = (style?.optInt("window_count", 3) ?: 3).coerceIn(1, 4)

        val wallH = H * 0.14f

        // 1. Floor + subtle wood plank lines
        p.style = Paint.Style.FILL
        p.color = floorCol
        c.drawRect(0f, wallH, W.toFloat(), H.toFloat(), p)

        p.color = 0x16000000
        p.strokeWidth = 1.5f
        var py = wallH + 22f
        while (py < H) {
            c.drawLine(0f, py, W.toFloat(), py, p)
            py += 24f
        }

        // Subtle studio rug under huddle area
        val huddleObj = layout?.optJSONObject("huddle")
        val hx = ((huddleObj?.optDouble("x", 0.50) ?: 0.50).toFloat()).coerceIn(0.18f, 0.82f) * W
        val hy = ((huddleObj?.optDouble("y", 0.52) ?: 0.52).toFloat()).coerceIn(0.22f, 0.82f) * H
        p.color = 0x22FFFFFF
        c.drawRoundRect(RectF(hx - 82f, hy - 48f, hx + 82f, hy + 48f), 16f, 16f, p)

        // 2. Back wall + Panoramic Windows
        p.color = wallCol
        c.drawRect(0f, 0f, W.toFloat(), wallH, p)
        p.color = 0xFF101520.toInt()
        c.drawRect(0f, wallH - 3f, W.toFloat(), wallH + 2f, p)

        val skyCol = when (tod) {
            "sunset" -> 0xFFE07A5F.toInt()
            "night" -> 0xFF0F1B33.toInt()
            else -> 0xFF4A90D9.toInt()
        }
        val winGap = 24f
        val winW = ((W - winGap * (winCount + 1)) / winCount).coerceAtMost(140f)
        val totalWinW = winCount * winW + (winCount - 1) * winGap
        val startWinX = (W - totalWinW) / 2f
        for (i in 0 until winCount) {
            val wx = startWinX + i * (winW + winGap)
            p.color = skyCol
            c.drawRoundRect(RectF(wx, 8f, wx + winW, wallH - 8f), 6f, 6f, p)
            p.style = Paint.Style.STROKE
            p.color = 0x55FFFFFF
            p.strokeWidth = 2f
            c.drawRoundRect(RectF(wx, 8f, wx + winW, wallH - 8f), 6f, 6f, p)
            p.style = Paint.Style.FILL
        }

        // 3. Whiteboard, Huddle Table, Lounge Sofa
        val wbObj = layout?.optJSONObject("whiteboard")
        val wbx = ((wbObj?.optDouble("x", 0.50) ?: 0.50).toFloat()).coerceIn(0.18f, 0.82f) * W
        val wby = wallH + 4f
        p.color = 0xFFE6EDF3.toInt()
        c.drawRoundRect(RectF(wbx - 54f, wby - 4f, wbx + 54f, wby + 10f), 4f, 4f, p)

        // Huddle table
        p.color = woodCol
        c.drawRoundRect(RectF(hx - 46f, hy - 24f, hx + 46f, hy + 24f), 12f, 12f, p)
        p.style = Paint.Style.STROKE
        p.color = 0x44FFFFFF
        p.strokeWidth = 2f
        c.drawRoundRect(RectF(hx - 46f, hy - 24f, hx + 46f, hy + 24f), 12f, 12f, p)
        p.style = Paint.Style.FILL

        // Coffee Lounge zone
        val lgObj = layout?.optJSONObject("lounge")
        val lx = ((lgObj?.optDouble("x", 0.90) ?: 0.90).toFloat()).coerceIn(0.12f, 0.92f) * W
        val ly = ((lgObj?.optDouble("y", 0.50) ?: 0.50).toFloat()).coerceIn(0.22f, 0.82f) * H
        p.color = 0xFF3A2D4F.toInt()
        c.drawRoundRect(RectF(lx - 26f, ly - 38f, lx + 26f, ly + 38f), 10f, 10f, p)
        p.color = 0xFF94A3B8.toInt()
        p.textSize = 11f
        p.textAlign = Paint.Align.CENTER
        p.typeface = Typeface.MONOSPACE
        c.drawText("☕", lx, ly + 4f, p)

        // 4. Extras (plants, lamps, bookshelves, custom crafted items)
        val extras = layout?.optJSONArray("extras")
        if (extras != null) {
            for (i in 0 until extras.length().coerceAtMost(14)) {
                val ex = extras.optJSONObject(i) ?: continue
                val exX = (ex.optDouble("x", 0.5).toFloat()).coerceIn(0.06f, 0.94f) * W
                val exY = (ex.optDouble("y", 0.5).toFloat()).coerceIn(0.18f, 0.90f) * H
                val kind = ex.optString("kind").lowercase()
                when (kind) {
                    "plant" -> {
                        p.color = 0xFF2D7A47.toInt()
                        c.drawCircle(exX, exY, 13f, p)
                        p.color = 0xFF4ADE80.toInt()
                        c.drawCircle(exX - 3f, exY - 3f, 7f, p)
                    }
                    "lamp" -> {
                        p.color = 0x33FBBF24
                        c.drawCircle(exX, exY, 20f, p)
                        p.color = 0xFFFBBF24.toInt()
                        c.drawCircle(exX, exY, 7f, p)
                    }
                    "bookshelf" -> {
                        p.color = woodCol
                        c.drawRoundRect(RectF(exX - 18f, exY - 8f, exX + 18f, exY + 8f), 3f, 3f, p)
                    }
                    "custom" -> {
                        p.color = 0x33A371F7
                        c.drawCircle(exX, exY, 15f, p)
                        val emoji = ex.optString("emoji").ifBlank { "✨" }
                        p.color = Color.WHITE
                        p.textSize = 15f
                        p.textAlign = Paint.Align.CENTER
                        c.drawText(emoji, exX, exY + 5f, p)
                    }
                    else -> {
                        p.color = 0xFF334155.toInt()
                        c.drawRoundRect(RectF(exX - 12f, exY - 9f, exX + 12f, exY + 9f), 4f, 4f, p)
                    }
                }
            }
        }

        // 5. Four Desks + Monitors
        val slots = office?.optJSONArray("slots") ?: JSONArray()
        val desksArr = layout?.optJSONArray("desks")
        val deskPos = Array(4) { i ->
            val dObj = if (desksArr != null && i < desksArr.length()) desksArr.optJSONObject(i) else null
            val dx = ((dObj?.optDouble("x", DEFAULT_DESKS[i][0].toDouble()) ?: DEFAULT_DESKS[i][0].toDouble()).toFloat()).coerceIn(0.13f, 0.87f) * W
            val dy = ((dObj?.optDouble("y", DEFAULT_DESKS[i][1].toDouble()) ?: DEFAULT_DESKS[i][1].toDouble()).toFloat()).coerceIn(0.20f, 0.84f) * H
            floatArrayOf(dx, dy)
        }

        for (i in 0 until 4) {
            val dx = deskPos[i][0]
            val dy = deskPos[i][1]
            val slot = if (i < slots.length()) slots.optJSONObject(i) else null
            val state = slot?.optString("state")?.lowercase().orEmpty()
            val busy = state == "running" || state == "working" || state == "planning" || state == "approval"

            // Desk wood surface
            p.color = woodCol
            c.drawRoundRect(RectF(dx - 44f, dy - 18f, dx + 44f, dy + 18f), 7f, 7f, p)
            p.style = Paint.Style.STROKE
            p.color = 0x33FFFFFF
            p.strokeWidth = 1.5f
            c.drawRoundRect(RectF(dx - 44f, dy - 18f, dx + 44f, dy + 18f), 7f, 7f, p)
            p.style = Paint.Style.FILL

            // Monitor glow
            p.color = if (busy) 0xFF3FB950.toInt() else 0xFF334155.toInt()
            c.drawRoundRect(RectF(dx - 16f, dy - 10f, dx + 16f, dy + 2f), 3f, 3f, p)
            if (busy) {
                p.color = 0x2A3FB950
                c.drawCircle(dx, dy - 4f, 24f, p)
            }
        }

        // Identify the most recent speaker from comms/messages so we can draw a live speech bubble over them
        val comms = office?.optJSONArray("comms") ?: lounge?.optJSONArray("messages")
        var lastSpeaker = ""
        var lastSnippet = ""
        if (comms != null) {
            for (i in 0 until comms.length()) {
                val m = comms.optJSONObject(i) ?: continue
                val who = m.optString("from").trim()
                if (AGENT_NAMES.any { it.equals(who, ignoreCase = true) }) {
                    lastSpeaker = who
                    lastSnippet = m.optString("text").trim()
                    break
                }
            }
        }

        // 6. Draw the 4 Agents moving around the Office
        // Time bucket advances every 12 seconds so idle agents visibly roam between desk, huddle, and lounge
        val phaseTick = (nowMs / 12000L).toInt()
        val bubbleQueue = ArrayList<Triple<Float, Float, String>>()

        for (i in 0 until 4) {
            val slot = if (i < slots.length()) slots.optJSONObject(i) else null
            val name = slot?.optString("name")?.ifBlank { AGENT_NAMES[i] } ?: AGENT_NAMES[i]
            val state = slot?.optString("state")?.lowercase().orEmpty()
            val busy = state == "running" || state == "working" || state == "planning" || state == "approval"

            val ax: Float
            val ay: Float
            if (busy) {
                // Seated at their desk
                ax = deskPos[i][0]
                ay = deskPos[i][1] + (if (deskPos[i][1] > H * 0.60f) -32f else 32f)
            } else {
                // Roaming naturally between huddle table, lounge, desk, and whiteboard
                val spot = (phaseTick + i * 2) % 4
                val jitterX = (cos((phaseTick + i * 1.7).toDouble()) * 16.0).toFloat()
                val jitterY = (sin((phaseTick + i * 1.3).toDouble()) * 12.0).toFloat()
                when (spot) {
                    0 -> { // Huddle table mingling
                        val ox = if (i % 2 == 0) -34f else 34f
                        val oy = if (i < 2) -30f else 30f
                        ax = (hx + ox + jitterX * 0.4f).coerceIn(36f, W - 36f)
                        ay = (hy + oy + jitterY * 0.4f).coerceIn(wallH + 24f, H - 28f)
                    }
                    1 -> { // Near coffee lounge
                        ax = (lx - 34f + jitterX * 0.5f).coerceIn(36f, W - 36f)
                        ay = (ly + (i - 1.5f) * 20f + jitterY * 0.4f).coerceIn(wallH + 24f, H - 28f)
                    }
                    2 -> { // At their desk checking notes
                        ax = deskPos[i][0] + jitterX * 0.5f
                        ay = (deskPos[i][1] + (if (deskPos[i][1] > H * 0.60f) -32f else 32f)).coerceIn(wallH + 24f, H - 28f)
                    }
                    else -> { // Near whiteboard / studio floor
                        ax = (wbx + (i - 1.5f) * 44f + jitterX * 0.4f).coerceIn(36f, W - 36f)
                        ay = (wallH + 44f + jitterY * 0.4f).coerceIn(wallH + 24f, H - 28f)
                    }
                }
            }

            val col = AGENT_COLORS[i % AGENT_COLORS.size]

            // Soft active halo
            p.color = if (busy) 0x553FB950 else (col and 0x00FFFFFF) or 0x33000000
            c.drawCircle(ax, ay, if (busy) 23f else 19f, p)

            // Agent body/avatar circle
            p.color = col
            c.drawCircle(ax, ay, 14f, p)
            p.style = Paint.Style.STROKE
            p.color = if (busy) 0xFF3FB950.toInt() else Color.WHITE
            p.strokeWidth = 2.5f
            c.drawCircle(ax, ay, 14f, p)
            p.style = Paint.Style.FILL

            // Initial letter inside avatar
            p.color = 0xFF0D1117.toInt()
            p.textSize = 14f
            p.typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            p.textAlign = Paint.Align.CENTER
            c.drawText(name.take(1).uppercase(), ax, ay + 5f, p)

            // Name tag pill beneath agent
            p.textSize = 11.5f
            p.typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            val tw = p.measureText(name)
            p.color = 0xCC0D1117.toInt()
            c.drawRoundRect(RectF(ax - tw / 2f - 6f, ay + 16f, ax + tw / 2f + 6f, ay + 32f), 6f, 6f, p)
            p.color = if (busy) 0xFF4ADE80.toInt() else 0xFFE6EDF3.toInt()
            c.drawText(name, ax, ay + 28f, p)

            // Queue speech bubble for active task or latest speaker
            if (busy) {
                val stTxt = slot?.optString("status")?.ifBlank { slot.optString("title") }.orEmpty().trim()
                if (stTxt.isNotEmpty()) bubbleQueue.add(Triple(ax, ay - 22f, "⚡ " + trimBubble(stTxt, 24)))
            } else if (lastSpeaker.equals(name, ignoreCase = true) && lastSnippet.isNotEmpty()) {
                bubbleQueue.add(Triple(ax, ay - 22f, trimBubble(lastSnippet, 28)))
            }
        }

        // 7. Dispatcher Visit cameo if active
        val dv = lounge?.optJSONObject("dispatcher_visit")
        if (dv != null && dv.optBoolean("active", false)) {
            val dx = hx
            val dy = (hy + 58f).coerceAtMost(H - 34f)
            p.color = accentCol
            c.drawCircle(dx, dy, 15f, p)
            p.color = Color.WHITE
            p.textSize = 13f
            p.textAlign = Paint.Align.CENTER
            c.drawText("❯", dx, dy + 5f, p)
            val dsay = dv.optString("say").ifBlank { "Checking in!" }
            bubbleQueue.add(Triple(dx, dy - 22f, trimBubble(dsay, 26)))
        }

        // 8. Draw speech bubbles on top so they're always legible
        p.textSize = 12f
        p.typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
        for ((bx, by, txt) in bubbleQueue.take(2)) {
            val bw = p.measureText(txt) + 18f
            val clampedX = bx.coerceIn(bw / 2f + 8f, W - bw / 2f - 8f)
            val clampedY = by.coerceIn(28f, H - 16f)
            val rect = RectF(clampedX - bw / 2f, clampedY - 22f, clampedX + bw / 2f, clampedY + 2f)
            p.color = 0xEE111827.toInt()
            c.drawRoundRect(rect, 9f, 9f, p)
            p.style = Paint.Style.STROKE
            p.color = accentCol
            p.strokeWidth = 1.8f
            c.drawRoundRect(rect, 9f, 9f, p)
            p.style = Paint.Style.FILL
            p.color = Color.WHITE
            p.textAlign = Paint.Align.CENTER
            c.drawText(txt, clampedX, clampedY - 6f, p)
        }

        // Offline overlay badge if PC wasn't reachable
        if (office == null) {
            p.color = 0xAA0D1117.toInt()
            c.drawRoundRect(RectF(W / 2f - 110f, H / 2f - 18f, W / 2f + 110f, H / 2f + 18f), 12f, 12f, p)
            p.color = 0xFF94A3B8.toInt()
            p.textSize = 14f
            p.typeface = Typeface.MONOSPACE
            p.textAlign = Paint.Align.CENTER
            c.drawText("Tap ↻ to sync live office", W / 2f, H / 2f + 5f, p)
        }

        return bmp
    }

    private fun trimBubble(s: String, max: Int): String {
        val clean = s.replace(Regex("\\s+"), " ").trim()
        return if (clean.length <= max) clean else clean.take(max - 1).trimEnd() + "…"
    }

    private fun parseHex(hex: String?, fallback: Int): Int {
        if (hex.isNullOrBlank()) return fallback
        return try {
            Color.parseColor(hex.trim())
        } catch (_: Exception) {
            fallback
        }
    }
}
