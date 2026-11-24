package com.cyberdeck.dispatch

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.RadialGradient
import android.graphics.Shader
import android.os.SystemClock
import android.util.AttributeSet
import android.view.View
import android.view.animation.LinearInterpolator
import java.util.Random
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * A glob, drawn the way the PC's pages draw one (drawOrb in web/glob.js): a soft glowing body with a white-hot core,
 * filled with small globs that are linked to each other by thin threads. Nothing is drawn round it: no ring, no
 * outline, no orbit arcs.
 *
 * Status is movement along the threads: [energy] sets how much moves and how fast, outwards from the core.
 * When the user is needed, [spikes] puts a crown round the rim: evenly spaced, every spike the same length.
 *
 * The one colour is @color/accent; every tint here is worked out from it. The glob turns slowly and pulses, unless
 * the system's "remove animations" setting is on, in which case it is drawn once and stays still.
 */
class GlobView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {

    /** The crown of spikes: the glob needs the user. */
    var spikes = false
        set(value) {
            if (field == value) return
            field = value
            invalidate()
        }

    /** 0..1: how hard the glob pulses and how much moves along its threads. */
    var energy = 0.3f
        set(value) {
            field = value.coerceIn(0f, 1f)
            invalidate()
        }

    // ---- the shape: a cloud of small globs round the core, fixed, so the glob keeps its character
    private val pos = FloatArray(COUNT * 3)          // x, y, z on a unit sphere (inner globs sit deeper)
    private val size = FloatArray(COUNT)
    private val links: IntArray                      // threads: pairs of globs
    private val linkPhase: FloatArray
    private val spokes: IntArray                     // threads from the core to the inner globs
    private val spokePhase: FloatArray
    private val spin: Float
    private val tilt: Float
    private val phase: Float
    private val seen = FloatArray(COUNT * 3)         // as projected this frame: x, y, nearness (0 back .. 1 front)

    // ---- where the motion has got to (advanced by the frame clock, so a change of energy never makes it jump)
    private var turn = 0.0
    private var flow = 0.0
    private var beat = 0.0
    private var flutter = 0.0
    private var lastFrame = 0L

    private val density = resources.displayMetrics.density
    private val tint = context.getColor(R.color.accent)
    private val hot = mix(tint, 0.5f)
    private val white = mix(tint, 0.92f)
    private var radius = 0f                          // the body's radius in pixels, before the pulse

    private val add = PorterDuffXfermode(PorterDuff.Mode.ADD)   // light adds up, as on the page's canvas
    private val bodyPaint = fill(0)
    private val farThread = stroke(alpha(tint, 0.17f))
    private val nearGlow = stroke(alpha(tint, 0.12f))
    private val nearThread = stroke(alpha(mix(tint, 0.3f), 0.6f))
    private val spokePaint = stroke(alpha(tint, 0.26f))
    private val beadPaint = fill(alpha(white, 0.95f))
    private val haloPaint = fill(alpha(tint, 0.2f))
    private val nodePaint = fill(alpha(mix(tint, 0.6f), 0.9f))
    private val coreGlowPaint = fill(0)
    private val corePaint = fill(0)
    private val spikeFill = fill(0)
    private val spikeEdge = stroke(0).apply { strokeJoin = Paint.Join.ROUND }

    private val farPath = Path()
    private val nearPath = Path()
    private val spokePath = Path()
    private val beadPath = Path()
    private val haloPath = Path()
    private val nodePath = Path()
    private val spikePath = Path()

    private val ticker = ValueAnimator.ofFloat(0f, 1f).apply {
        duration = 1000
        repeatCount = ValueAnimator.INFINITE
        interpolator = LinearInterpolator()
        addUpdateListener { frame() }
    }

    init {
        val rnd = Random(SEED)
        val deep = ArrayList<Int>()
        for (i in 0 until COUNT) {
            val y = 1f - 2f * (i + 0.5f) / COUNT
            val ring = sqrt(1f - y * y)
            val angle = i * 2.39996f + (rnd.nextFloat() - 0.5f) * 0.6f
            val inner = rnd.nextFloat() < 0.3f
            val depth = if (inner) 0.4f + rnd.nextFloat() * 0.35f else 0.84f + rnd.nextFloat() * 0.16f
            pos[i * 3] = cos(angle) * ring * depth
            pos[i * 3 + 1] = (y + (rnd.nextFloat() - 0.5f) * 0.1f) * depth
            pos[i * 3 + 2] = sin(angle) * ring * depth
            size[i] = 0.6f + rnd.nextFloat() * 0.9f
            if (inner) deep.add(i)
        }
        // each small glob is tied to its two or three nearest neighbours
        val pairs = ArrayList<Int>()
        val phases = ArrayList<Float>()
        val tied = HashSet<Int>()
        for (i in 0 until COUNT) {
            val nearest = (0 until COUNT).filter { it != i }.sortedBy { j ->
                val dx = pos[i * 3] - pos[j * 3]
                val dy = pos[i * 3 + 1] - pos[j * 3 + 1]
                val dz = pos[i * 3 + 2] - pos[j * 3 + 2]
                dx * dx + dy * dy + dz * dz
            }
            for (j in nearest.take(if (rnd.nextFloat() < 0.4f) 3 else 2)) {
                if (tied.add(min(i, j) * 1000 + max(i, j))) {
                    pairs.add(i)
                    pairs.add(j)
                    phases.add(rnd.nextFloat())
                }
            }
        }
        links = pairs.toIntArray()
        linkPhase = phases.toFloatArray()
        spokes = deep.toIntArray()
        spokePhase = FloatArray(deep.size) { rnd.nextFloat() }
        spin = (if (rnd.nextFloat() < 0.5f) -1f else 1f) * (0.1f + rnd.nextFloat() * 0.14f)
        tilt = (rnd.nextFloat() - 0.5f) * 0.8f
        phase = rnd.nextFloat() * 6.28f

        val a = context.obtainStyledAttributes(attrs, R.styleable.GlobView)
        spikes = a.getBoolean(R.styleable.GlobView_spikes, false)
        energy = a.getFloat(R.styleable.GlobView_energy, 0.3f)
        a.recycle()

        advance(STILL_AT)   // the pose it holds when it does not move
    }

    private fun fill(color: Int) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        this.color = color
        xfermode = add
    }

    private fun stroke(color: Int) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        this.color = color
        xfermode = add
    }

    // ------------------------------------------------------------------ motion

    private fun advance(seconds: Double) {
        turn += seconds * spin * (1 + 1.4 * energy)
        flow += seconds * (0.22 + 1.2 * energy)
        beat += seconds * (1.5 + 2.6 * energy)
        flutter += seconds * 5
    }

    private fun frame() {
        val now = SystemClock.uptimeMillis()
        advance(min(0.1, (now - lastFrame) / 1000.0))
        lastFrame = now
        invalidate()
    }

    /** Runs only while the view is on screen, and not at all when the user has turned animations off. */
    private fun setRunning(on: Boolean) {
        if (on && ValueAnimator.areAnimatorsEnabled()) {
            if (!ticker.isStarted) {
                lastFrame = SystemClock.uptimeMillis()
                ticker.start()
            }
        } else if (ticker.isStarted) {
            ticker.cancel()
        }
    }

    override fun onVisibilityAggregated(isVisible: Boolean) {
        super.onVisibilityAggregated(isVisible)
        setRunning(isVisible)
    }

    override fun onDetachedFromWindow() {
        setRunning(false)
        super.onDetachedFromWindow()
    }

    // ------------------------------------------------------------------ drawing

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        // room round the body for its glow and for the crown of spikes
        radius = min(w - paddingLeft - paddingRight, h - paddingTop - paddingBottom) / 2f / ROOM
        if (radius < 2f) return
        val r = radius
        bodyPaint.shader = RadialGradient(
            0f, 0f, r * 1.18f,
            intArrayOf(alpha(tint, 0.15f), alpha(tint, 0.06f), alpha(tint, 0.12f), alpha(tint, 0f)),
            floatArrayOf(0f, 0.5f, 0.86f, 1f), Shader.TileMode.CLAMP
        )
        coreGlowPaint.shader = RadialGradient(
            0f, 0f, r * 0.6f,
            intArrayOf(alpha(tint, 0.5f), alpha(tint, 0.15f), alpha(tint, 0f)),
            floatArrayOf(0f, 0.5f, 1f), Shader.TileMode.CLAMP
        )
        corePaint.shader = RadialGradient(
            0f, 0f, r * CORE,
            intArrayOf(alpha(white, 0.95f), alpha(hot, 0.7f), alpha(tint, 0f)),
            floatArrayOf(0f, 0.4f, 1f), Shader.TileMode.CLAMP
        )
        val thin = (r / density * 0.007f).coerceIn(0.5f, 1.4f) * density
        farThread.strokeWidth = thin
        spokePaint.strokeWidth = thin
        nearThread.strokeWidth = thin * 1.3f
        nearGlow.strokeWidth = thin * 4f
        spikeEdge.strokeWidth = max(0.8f * density, r * 0.012f)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val r0 = radius
        if (r0 < 2f) return
        val e = energy
        val pulse = 1f + (0.02f + 0.04f * e) * sin(beat + phase).toFloat()
        val r = r0 * pulse
        val saved = canvas.save()
        canvas.translate(
            paddingLeft + (width - paddingLeft - paddingRight) / 2f,
            paddingTop + (height - paddingTop - paddingBottom) / 2f
        )

        // the body: a soft glow, no outline
        canvas.save()
        canvas.scale(pulse, pulse)
        canvas.drawCircle(0f, 0f, r0 * 1.18f, bodyPaint)
        canvas.restore()

        // turn the cloud and project it
        val cr = cos(turn).toFloat()
        val sr = sin(turn).toFloat()
        val ct = cos(tilt)
        val st = sin(tilt)
        val p = seen
        for (i in 0 until COUNT) {
            val x = pos[i * 3]
            val y = pos[i * 3 + 1]
            val z = pos[i * 3 + 2]
            val x1 = x * cr + z * sr
            val z1 = -x * sr + z * cr
            p[i * 3] = x1 * r
            p[i * 3 + 1] = (y * ct - z1 * st) * r
            p[i * 3 + 2] = (y * st + z1 * ct + 1f) / 2f
        }

        // threads linking the small globs: far ones faint, near ones bright
        farPath.rewind()
        nearPath.rewind()
        for (k in linkPhase.indices) {
            val a = links[k * 2] * 3
            val b = links[k * 2 + 1] * 3
            val path = if ((p[a + 2] + p[b + 2]) / 2f > 0.5f) nearPath else farPath
            path.moveTo(p[a], p[a + 1])
            path.lineTo(p[b], p[b + 1])
        }
        canvas.drawPath(farPath, farThread)
        if (r0 > 30f * density) canvas.drawPath(nearPath, nearGlow)
        canvas.drawPath(nearPath, nearThread)
        spokePath.rewind()
        for (i in spokes) {
            spokePath.moveTo(0f, 0f)
            spokePath.lineTo(p[i * 3], p[i * 3 + 1])
        }
        canvas.drawPath(spokePath, spokePaint)

        // movement along the threads: slow and sparse at rest, quick and everywhere while it works
        val share = 0.14f + 0.75f * e
        val bead = max(0.9f * density, r * 0.016f)
        beadPath.rewind()
        for (k in linkPhase.indices) {
            val ph = linkPhase[k]
            if (ph > share) continue
            val a = links[k * 2] * 3
            val b = links[k * 2 + 1] * 3
            if ((p[a + 2] + p[b + 2]) / 2f < 0.35f) continue
            val u = part(flow * (0.6 + ph) + ph * 9)
            beadPath.addCircle(p[a] + (p[b] - p[a]) * u, p[a + 1] + (p[b + 1] - p[a + 1]) * u, bead, Path.Direction.CW)
        }
        for (k in spokes.indices) {   // out from the core
            val ph = spokePhase[k]
            if (ph > share + 0.2f) continue
            val a = spokes[k] * 3
            val u = part(flow * (0.7 + ph) + ph * 5)
            beadPath.addCircle(p[a] * u, p[a + 1] * u, bead, Path.Direction.CW)
        }
        canvas.drawPath(beadPath, beadPaint)

        // the small globs themselves: a halo, then a bright body
        haloPath.rewind()
        nodePath.rewind()
        val unit = max(0.7f * density, r * 0.02f)
        for (i in 0 until COUNT) {
            val near = p[i * 3 + 2]
            val s = unit * size[i] * (0.55f + 0.7f * near)
            if (near >= 0.45f) haloPath.addCircle(p[i * 3], p[i * 3 + 1], s * 2.7f, Path.Direction.CW)
            nodePath.addCircle(p[i * 3], p[i * 3 + 1], s, Path.Direction.CW)
        }
        canvas.drawPath(haloPath, haloPaint)
        canvas.drawPath(nodePath, nodePaint)

        // the core: a warm glow, then white-hot
        canvas.save()
        canvas.scale(pulse, pulse)
        canvas.drawCircle(0f, 0f, r0 * 0.6f, coreGlowPaint)
        canvas.restore()
        val core = (0.2f + 0.06f * e) / CORE * pulse * (1f + 0.08f * sin(flutter + phase).toFloat())
        canvas.save()
        canvas.scale(core, core)
        canvas.drawCircle(0f, 0f, r0 * CORE, corePaint)
        canvas.restore()

        // spikes: an even crown round the rim, every spike the same, all moving together
        if (spikes) {
            val level = 0.8f + 0.1f * sin(flutter * 0.5).toFloat()
            val count = (r / density * 0.42f).roundToInt().coerceIn(14, 44)
            val step = TURN / count
            val half = step * 0.3f
            val base = r * 1.03f
            val tip = base + r * (0.06f + 0.22f * level)
            spikePath.rewind()
            for (k in 0 until count) {
                val a = k * step - TURN / 4f   // one spike points straight up
                spikePath.moveTo(cos(a - half) * base, sin(a - half) * base)
                spikePath.lineTo(cos(a) * tip, sin(a) * tip)
                spikePath.lineTo(cos(a + half) * base, sin(a + half) * base)
            }
            spikeFill.color = alpha(tint, 0.14f + 0.2f * level)
            spikeEdge.color = alpha(white, 0.35f + 0.55f * level)
            canvas.drawPath(spikePath, spikeFill)
            canvas.drawPath(spikePath, spikeEdge)
        }
        canvas.restoreToCount(saved)
    }

    private companion object {
        const val COUNT = 40          // small globs
        const val SEED = 7L
        const val STILL_AT = 1.3      // seconds into the motion: the pose held when animations are off
        const val ROOM = 1.34f        // the view's half-size over the body's radius: glow and spikes need the rest
        const val CORE = 0.2f         // the core's radius at rest, as a share of the body's
        const val TURN = 6.2832f

        /** The fractional part: where along its thread a moving bead is. */
        fun part(v: Double): Float = (v - Math.floor(v)).toFloat()

        /** The colour, mixed towards white. */
        fun mix(c: Int, w: Float): Int = Color.rgb(
            (Color.red(c) + (255 - Color.red(c)) * w).roundToInt(),
            (Color.green(c) + (255 - Color.green(c)) * w).roundToInt(),
            (Color.blue(c) + (255 - Color.blue(c)) * w).roundToInt()
        )

        fun alpha(c: Int, a: Float): Int =
            Color.argb((a.coerceIn(0f, 1f) * 255).roundToInt(), Color.red(c), Color.green(c), Color.blue(c))
    }
}
