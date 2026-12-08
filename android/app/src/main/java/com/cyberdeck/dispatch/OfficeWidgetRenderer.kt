package com.cyberdeck.dispatch

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * Renders a crisp 2D top-down live visual representation of the Agent Office room onto a Bitmap
 * for the Android home-screen AppWidget:
 * - Live themed studio floor/walls, panoramic Day/Sunset/Night windows, desks, huddle, lounge & custom items
 * - Each agent rendered as their self-chosen 2D vector Object Skin (with fallback avatar)
 * - Smooth per-second roaming motion between desks, huddle table, whiteboard, and lounge
 * - Live speech bubbles, Dispatcher visit cameo, and 🏆 pending reward indicator
 */
object OfficeWidgetRenderer {
    private const val W = 720
    private const val H = 400

    private val AGENT_NAMES = arrayOf("Atlas", "Nova", "Koda", "Vega")
    private val AGENT_COLORS = intArrayOf(
        0xFF58A6FF.toInt(), // Atlas
        0xFFA371F7.toInt(), // Nova
        0xFF3FB950.toInt(), // Koda
        0xFFD97757.toInt(), // Vega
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
        val pets = lounge?.optJSONObject("pets")

        val floorCol = parseHex(style?.optString("floor_color"), 0xFF2B231D.toInt())
        val wallCol = parseHex(style?.optString("wall_color"), 0xFF1C222E.toInt())
        val woodCol = parseHex(style?.optString("wood_color"), 0xFF5C402C.toInt())
        val accentCol = parseHex(style?.optString("accent_color"), 0xFFD97757.toInt())
        val tod = style?.optString("time_of_day")?.lowercase() ?: "day"
        val winCount = (style?.optInt("window_count", 3) ?: 3).coerceIn(1, 4)

        val wallH = H * 0.14f
        val tSec = nowMs / 1000.0

        // 1. Floor + wood plank lines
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

        // Studio rug under huddle area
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

        // 3. Whiteboard, Huddle Table, Coffee Lounge
        val wbObj = layout?.optJSONObject("whiteboard")
        val wbx = ((wbObj?.optDouble("x", 0.50) ?: 0.50).toFloat()).coerceIn(0.18f, 0.82f) * W
        val wby = wallH + 4f
        p.color = 0xFFE6EDF3.toInt()
        c.drawRoundRect(RectF(wbx - 54f, wby - 4f, wbx + 54f, wby + 10f), 4f, 4f, p)

        p.color = woodCol
        c.drawRoundRect(RectF(hx - 46f, hy - 24f, hx + 46f, hy + 24f), 12f, 12f, p)
        p.style = Paint.Style.STROKE
        p.color = 0x44FFFFFF
        p.strokeWidth = 2f
        c.drawRoundRect(RectF(hx - 46f, hy - 24f, hx + 46f, hy + 24f), 12f, 12f, p)
        p.style = Paint.Style.FILL

        val lgObj = layout?.optJSONObject("lounge")
        val lx = ((lgObj?.optDouble("x", 0.90) ?: 0.90).toFloat()).coerceIn(0.12f, 0.92f) * W
        val ly = ((lgObj?.optDouble("y", 0.50) ?: 0.50).toFloat()).coerceIn(0.22f, 0.82f) * H
        p.color = 0xFF3A2D4F.toInt()
        c.drawRoundRect(RectF(lx - 26f, ly - 38f, lx + 26f, ly + 38f), 10f, 10f, p)
        p.color = 0xFF94A3B8.toInt()
        p.textSize = 13f
        p.textAlign = Paint.Align.CENTER
        p.typeface = Typeface.MONOSPACE
        c.drawText("☕", lx, ly + 5f, p)

        // 4. Extras (plants, lamps, bookshelves, custom items & trophies)
        val extras = layout?.optJSONArray("extras")
        if (extras != null) {
            for (i in 0 until extras.length().coerceAtMost(18)) {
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
                        val shapes = ex.optJSONArray("shapes")
                        if (shapes != null && shapes.length() > 0) {
                            drawVectorShapes(c, exX, exY, shapes, 0.85f)
                        } else {
                            p.color = 0x33A371F7
                            c.drawCircle(exX, exY, 15f, p)
                            val emoji = ex.optString("emoji").ifBlank { "✨" }
                            p.color = Color.WHITE
                            p.textSize = 15f
                            p.textAlign = Paint.Align.CENTER
                            c.drawText(emoji, exX, exY + 5f, p)
                        }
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

            p.color = woodCol
            c.drawRoundRect(RectF(dx - 44f, dy - 18f, dx + 44f, dy + 18f), 7f, 7f, p)
            p.style = Paint.Style.STROKE
            p.color = 0x33FFFFFF
            p.strokeWidth = 1.5f
            c.drawRoundRect(RectF(dx - 44f, dy - 18f, dx + 44f, dy + 18f), 7f, 7f, p)
            p.style = Paint.Style.FILL

            p.color = if (busy) 0xFF3FB950.toInt() else 0xFF334155.toInt()
            c.drawRoundRect(RectF(dx - 16f, dy - 10f, dx + 16f, dy + 2f), 3f, 3f, p)
            if (busy) {
                p.color = 0x2A3FB950
                c.drawCircle(dx, dy - 4f, 24f, p)
            }
        }

        // Most recent speaker for speech bubble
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

        // 6. Draw the 4 Agents smoothly moving around the Office with their Custom Object Skins!
        val bubbleQueue = ArrayList<Triple<Float, Float, String>>()
        for (i in 0 until 4) {
            val slot = if (i < slots.length()) slots.optJSONObject(i) else null
            val name = slot?.optString("name")?.ifBlank { AGENT_NAMES[i] } ?: AGENT_NAMES[i]
            val pet = pets?.optJSONObject(name)
            val level = pet?.optInt("level", 1) ?: 1
            val avatar = pet?.optJSONObject("avatar")
            val avatarShapes = avatar?.optJSONArray("shapes")
            val avatarEmoji = avatar?.optString("emoji")?.ifBlank { "" } ?: ""
            val state = slot?.optString("state")?.lowercase().orEmpty()
            val busy = state == "running" || state == "working" || state == "planning" || state == "approval"

            val ax: Float
            val ay: Float
            if (busy) {
                ax = deskPos[i][0]
                ay = deskPos[i][1] + (if (deskPos[i][1] > H * 0.60f) -32f else 32f)
            } else {
                // Smooth continuous gliding between 4 room waypoints (desk, huddle, lounge, whiteboard)
                val waypoints = arrayOf(
                    floatArrayOf(deskPos[i][0], (deskPos[i][1] + (if (deskPos[i][1] > H * 0.60f) -32f else 32f)).coerceIn(wallH + 24f, H - 30f)),
                    floatArrayOf((hx + (if (i % 2 == 0) -36f else 36f)).coerceIn(38f, W - 38f), (hy + (if (i < 2) -30f else 30f)).coerceIn(wallH + 24f, H - 30f)),
                    floatArrayOf((lx - 38f).coerceIn(38f, W - 38f), (ly + (i - 1.5f) * 22f).coerceIn(wallH + 24f, H - 30f)),
                    floatArrayOf((wbx + (i - 1.5f) * 48f).coerceIn(38f, W - 38f), (wallH + 46f).coerceIn(wallH + 24f, H - 30f)),
                )
                // Each agent glides along a 16-second leg with smooth ease-in-out
                val legSec = 16.0
                val shifted = (tSec + i * 5.3) / legSec
                val idx0 = (shifted.toInt()) % waypoints.size
                val idx1 = (idx0 + 1) % waypoints.size
                val frac = (shifted - shifted.toInt()).toFloat()
                // Smoothstep easing so they pause briefly at spots then walk smoothly
                val ease = ((1.0 - cos(frac * PI)) * 0.5).toFloat()
                ax = waypoints[idx0][0] + (waypoints[idx1][0] - waypoints[idx0][0]) * ease
                ay = waypoints[idx0][1] + (waypoints[idx1][1] - waypoints[idx0][1]) * ease
            }

            val bob = (sin(tSec * 3.5 + i * 1.4) * 2.4).toFloat()
            val col = parseHex(avatar?.optString("accent"), AGENT_COLORS[i % AGENT_COLORS.size])

            // Floor shadow
            p.color = 0x55000000
            c.drawOval(RectF(ax - 14f, ay + 10f, ax + 14f, ay + 17f), p)

            // Active / Signature pulse ring
            p.color = if (busy) 0x553FB950 else (col and 0x00FFFFFF) or 0x38000000
            c.drawCircle(ax, ay + bob, if (busy) 24f else 20f, p)

            // Draw Custom Vector Object Skin if available, else signature avatar
            if (avatarShapes != null && avatarShapes.length() > 0) {
                drawVectorShapes(c, ax, ay + bob, avatarShapes, 1.05f)
            } else {
                p.color = col
                c.drawCircle(ax, ay + bob, 14f, p)
                p.style = Paint.Style.STROKE
                p.color = if (busy) 0xFF3FB950.toInt() else Color.WHITE
                p.strokeWidth = 2.5f
                c.drawCircle(ax, ay + bob, 14f, p)
                p.style = Paint.Style.FILL
                p.color = 0xFF0D1117.toInt()
                p.textSize = 14f
                p.typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
                p.textAlign = Paint.Align.CENTER
                c.drawText(name.take(1).uppercase(), ax, ay + 5f + bob, p)
            }

            // 5.5 Draw 4-Row Trophy Bookcase (Row 1: Atlas, Row 2: Nova, Row 3: Koda, Row 4: Vega)
            val tcx = W * 0.10f
            val tcy = H * 0.84f
            p.color = 0xFF2D1F16.toInt()
            c.drawRoundRect(RectF(tcx - 32f, tcy - 28f, tcx + 32f, tcy + 28f), 6f, 6f, p)
            p.style = Paint.Style.STROKE
            p.color = 0xFFFBBF24.toInt()
            p.strokeWidth = 1.6f
            c.drawRoundRect(RectF(tcx - 32f, tcy - 28f, tcx + 32f, tcy + 28f), 6f, 6f, p)
            p.style = Paint.Style.FILL
            for (rIdx in 0 until 4) {
                val ry = tcy - 23f + rIdx * 12f
                p.color = 0xAA0D1117.toInt()
                c.drawRect(tcx - 28f, ry, tcx + 28f, ry + 10f, p)
                p.color = AGENT_COLORS[rIdx]
                c.drawRect(tcx - 28f, ry, tcx - 25f, ry + 10f, p)
                val trs = pets?.optJSONObject(AGENT_NAMES[rIdx])?.optJSONArray("trophies")
                val nTr = trs?.length() ?: 0
                if (nTr > 0) {
                    p.color = 0xFFFDE047.toInt()
                    for (ti in 0 until nTr.coerceAtMost(5)) {
                        c.drawCircle(tcx - 18f + ti * 10f, ry + 5f, 3.2f, p)
                    }
                }
            }

            // Always-identifiable Name + Level + 3D World location pill beneath agent
            val worldLoc = lounge?.optJSONObject("world")?.optJSONObject("agents")?.optJSONObject(name)?.optString("location")?.lowercase().orEmpty()
            val locEmoji = when (worldLoc) {
                "home" -> "🏡"
                "store" -> "🛒"
                "gym" -> "🏋️"
                "pool" -> "🏊"
                else -> ""
            }
            val idText = (if (locEmoji.isNotEmpty() && !busy) "$locEmoji" else if (avatarEmoji.isNotEmpty()) "$avatarEmoji" else "") + "$name·L$level"
            p.textSize = 11f
            p.typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            p.textAlign = Paint.Align.CENTER
            val tw = p.measureText(idText)
            p.color = 0xD80D1117.toInt()
            c.drawRoundRect(RectF(ax - tw / 2f - 6f, ay + 16f, ax + tw / 2f + 6f, ay + 32f), 6f, 6f, p)
            p.color = if (busy) 0xFF4ADE80.toInt() else 0xFFE6EDF3.toInt()
            c.drawText(idText, ax, ay + 28f, p)

            if (busy) {
                val stTxt = slot?.optString("status")?.ifBlank { slot.optString("title") }.orEmpty().trim()
                if (stTxt.isNotEmpty()) bubbleQueue.add(Triple(ax, ay - 22f + bob, "⚡ " + trimBubble(stTxt, 24)))
            } else if (lastSpeaker.equals(name, ignoreCase = true) && lastSnippet.isNotEmpty()) {
                bubbleQueue.add(Triple(ax, ay - 22f + bob, trimBubble(lastSnippet, 28)))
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

        // 8. Speech bubbles on top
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

        // 9. Pending Trophy Reward pill in top-right of stage
        val pendingRew = lounge?.optJSONArray("pending_rewards")
        if (pendingRew != null && pendingRew.length() > 0) {
            val badge = "🏆 ${pendingRew.length()} Reward!"
            p.textSize = 11.5f
            p.typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            val rw = p.measureText(badge) + 16f
            val rx = W - rw - 10f
            val ry = wallH + 8f
            p.color = 0xE678350F.toInt()
            c.drawRoundRect(RectF(rx, ry, rx + rw, ry + 22f), 11f, 11f, p)
            p.style = Paint.Style.STROKE
            p.color = 0xFFFBBF24.toInt()
            p.strokeWidth = 1.5f
            c.drawRoundRect(RectF(rx, ry, rx + rw, ry + 22f), 11f, 11f, p)
            p.style = Paint.Style.FILL
            p.color = 0xFFFEF08A.toInt()
            p.textAlign = Paint.Align.CENTER
            c.drawText(badge, rx + rw / 2f, ry + 15f, p)
        }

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

    private fun drawVectorShapes(c: Canvas, cx: Float, cy: Float, shapes: JSONArray, scale: Float) {
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        for (i in 0 until shapes.length().coerceAtMost(10)) {
            val sh = shapes.optJSONObject(i) ?: continue
            val type = sh.optString("type").lowercase()
            val fillHex = sh.optString("fill").trim()
            val strokeHex = sh.optString("stroke").trim()
            val sx = cx + sh.optDouble("x", 0.0).toFloat() * scale
            val sy = cy + sh.optDouble("y", 0.0).toFloat() * scale

            fun applyFillAndStroke(drawFn: (Paint) -> Unit) {
                if (fillHex.isNotEmpty()) {
                    p.style = Paint.Style.FILL
                    p.color = parseHex(fillHex, 0xFF38BDF8.toInt())
                    drawFn(p)
                }
                if (strokeHex.isNotEmpty()) {
                    p.style = Paint.Style.STROKE
                    p.strokeWidth = 1.8f
                    p.color = parseHex(strokeHex, 0xFFE2E8F0.toInt())
                    drawFn(p)
                }
            }

            when (type) {
                "rect" -> {
                    val rw = sh.optDouble("w", 14.0).toFloat() * scale
                    val rh = sh.optDouble("h", 12.0).toFloat() * scale
                    val r = RectF(sx, sy, sx + rw, sy + rh)
                    applyFillAndStroke { c.drawRoundRect(r, 3.5f, 3.5f, it) }
                }
                "circle" -> {
                    val rad = (sh.optDouble("r", 6.0).toFloat() * scale).coerceAtLeast(2f)
                    applyFillAndStroke { c.drawCircle(sx, sy, rad, it) }
                }
                "ellipse" -> {
                    val rw = (sh.optDouble("w", 14.0).toFloat() * scale).coerceAtLeast(4f)
                    val rh = (sh.optDouble("h", 10.0).toFloat() * scale).coerceAtLeast(4f)
                    val r = RectF(sx - rw / 2f, sy - rh / 2f, sx + rw / 2f, sy + rh / 2f)
                    applyFillAndStroke { c.drawOval(r, it) }
                }
                "triangle" -> {
                    val tw = (sh.optDouble("w", 14.0).toFloat() * scale).coerceAtLeast(4f)
                    val th = (sh.optDouble("h", 12.0).toFloat() * scale).coerceAtLeast(4f)
                    val path = Path().apply {
                        moveTo(sx, sy - th / 2f)
                        lineTo(sx + tw / 2f, sy + th / 2f)
                        lineTo(sx - tw / 2f, sy + th / 2f)
                        close()
                    }
                    applyFillAndStroke { c.drawPath(path, it) }
                }
                "line" -> {
                    val x2 = cx + sh.optDouble("x2", 8.0).toFloat() * scale
                    val y2 = cy + sh.optDouble("y2", 0.0).toFloat() * scale
                    p.style = Paint.Style.STROKE
                    p.strokeWidth = 2f
                    p.color = parseHex(strokeHex.ifEmpty { fillHex }, 0xFF94A3B8.toInt())
                    c.drawLine(sx, sy, x2, y2, p)
                }
            }
        }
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
