package com.example.tvapp

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.drawable.BitmapDrawable
import android.os.SystemClock
import android.util.AttributeSet
import android.widget.ImageView
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

class WaveDistortionImageView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : ImageView(context, attrs, defStyleAttr) {

    var isKinescopeMode: Boolean = false
    var distortionPower: Float = 1.0f
    var distortionSpeed: Float = 1.0f

    private val meshWidth = 24
    private val meshHeight = 24
    private val totalPoints = (meshWidth + 1) * (meshHeight + 1)
    private val origVerts = FloatArray(totalPoints * 2)
    private val drawVerts = FloatArray(totalPoints * 2)
    private val kinescopeFactors = FloatArray(totalPoints)

    private var patchBmp: Bitmap? = null
    private var isDistortionActive = true
    private var startTime = SystemClock.uptimeMillis()
    private var lastBw = -1f
    private var lastBh = -1f
    private var lastVw = -1
    private var lastVh = -1
    private var centerX = 0f
    private var centerY = 0f
    private var currentScale = 1f
    private var density = 1f

    init {
        density = context.resources.displayMetrics.density
        if (id == R.id.art_tv) {
            isKinescopeMode = true
        }
    }

    fun startDistortion() {
        if (!isDistortionActive) {
            isDistortionActive = true
            postInvalidateOnAnimation()
        }
    }

    fun stopDistortion() {
        if (isDistortionActive) {
            isDistortionActive = false
            invalidate()
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        isDistortionActive = true
        postInvalidateOnAnimation()
    }

    override fun onDetachedFromWindow() {
        isDistortionActive = false
        super.onDetachedFromWindow()
        patchBmp?.recycle()
        patchBmp = null
    }

    private fun recomputeMesh(bmp: Bitmap, bw: Float, bh: Float, vw: Int, vh: Int) {
        lastBw = bw
        lastBh = bh
        lastVw = vw
        lastVh = vh

        val scale: Float
        val dx: Float
        val dy: Float

        if (bw * vh > vw * bh) {
            scale = vh.toFloat() / bh
            dx = (vw.toFloat() - bw * scale) * 0.5f
            dy = 0f
        } else {
            scale = vw.toFloat() / bw
            dx = 0f
            dy = (vh.toFloat() - bh * scale) * 0.5f
        }
        currentScale = scale

        val rdx = dx.roundToInt().toFloat()
        val rdy = dy.roundToInt().toFloat()

        if (isKinescopeMode) {
            val patchX = 665
            val patchY = 705
            val patchW = 106
            val patchH = 86

            if (patchX + patchW <= bmp.width && patchY + patchH <= bmp.height) {
                if (patchBmp == null || patchBmp!!.isRecycled || patchBmp!!.width != patchW || patchBmp!!.height != patchH) {
                    patchBmp?.recycle()
                    patchBmp = Bitmap.createBitmap(bmp, patchX, patchY, patchW, patchH)
                }
            } else {
                patchBmp?.recycle()
                patchBmp = null
                return
            }

            val destLeft = rdx + patchX * scale
            val destTop = rdy + patchY * scale
            val pw = patchW * scale
            val ph = patchH * scale

            centerX = destLeft + 53.0f * scale
            centerY = destTop + 43.0f * scale
            val radiusX = 42.0f * scale
            val radiusY = 32.0f * scale

            var index = 0
            for (y in 0..meshHeight) {
                val fy = y.toFloat() / meshHeight
                val py = destTop + fy * ph
                for (x in 0..meshWidth) {
                    val fx = x.toFloat() / meshWidth
                    val px = destLeft + fx * pw
                    origVerts[index * 2] = px
                    origVerts[index * 2 + 1] = py

                    val du = (abs(px - centerX) / radiusX).toDouble()
                    val dv = (abs(py - centerY) / radiusY).toDouble()
                    val kdist = (du.pow(2.6) + dv.pow(2.6)).pow(1.0 / 2.6).toFloat()
                    if (kdist < 1f) {
                        val t = 1f - kdist
                        kinescopeFactors[index] = t * t * (3f - 2f * t)
                    } else {
                        kinescopeFactors[index] = 0f
                    }

                    index++
                }
            }
        } else {
            centerX = rdx + 0.495f * bw * scale
            centerY = rdy + 0.425f * bh * scale

            var index = 0
            for (y in 0..meshHeight) {
                val fy = y.toFloat() / meshHeight
                val py = rdy + fy * bh * scale
                for (x in 0..meshWidth) {
                    val fx = x.toFloat() / meshWidth
                    val px = rdx + fx * bw * scale
                    origVerts[index * 2] = px
                    origVerts[index * 2 + 1] = py
                    index++
                }
            }
        }
    }

    override fun onDraw(canvas: Canvas) {
        val d = drawable
        val bmp: Bitmap? = (d as? BitmapDrawable)?.bitmap
        if (bmp == null || bmp.isRecycled || width <= 0 || height <= 0) {
            super.onDraw(canvas)
            return
        }

        if (isKinescopeMode) {
            super.onDraw(canvas)

            if (!isDistortionActive) {
                return
            }

            val bw = bmp.width.toFloat()
            val bh = bmp.height.toFloat()
            val vw = width
            val vh = height

            if (bw != lastBw || bh != lastBh || vw != lastVw || vh != lastVh || patchBmp == null || patchBmp!!.isRecycled) {
                recomputeMesh(bmp, bw, bh, vw, vh)
            }

            val patch = patchBmp
            if (patch == null || patch.isRecycled) {
                return
            }

            val rawTime = (SystemClock.uptimeMillis() - startTime) / 1000f
            val time = rawTime * distortionSpeed
            val scale = currentScale.coerceAtLeast(0.01f)
            val pwr = distortionPower

            for (i in 0 until totalPoints) {
                val ox = origVerts[i * 2]
                val oy = origVerts[i * 2 + 1]
                val factor = kinescopeFactors[i]

                if (factor <= 0f) {
                    drawVerts[i * 2] = ox
                    drawVerts[i * 2 + 1] = oy
                    continue
                }

                val scanWave1 = sin(oy * (0.07f / scale) - time * 4.5f) * (2.8f * density) * pwr
                val scanWave2 = sin(oy * (0.18f / scale) + time * 7.0f) * (1.2f * density) * pwr
                val scanTotal = scanWave1 + scanWave2

                val rx = ox - centerX
                val ry = oy - centerY
                val dist = sqrt(rx * rx + ry * ry).coerceAtLeast(1f)
                val nx = rx / dist
                val ny = ry / dist

                val ripple = sin(dist * (0.12f / scale) - time * 5.2f) * (2.2f * density) * pwr

                val glitchCycle = (rawTime * 4f).toInt() % 9
                val glitch = if (glitchCycle == 0) sin(oy * (0.3f / scale) + rawTime * 20f) * (2.2f * density) * pwr else 0f

                val dispX = (scanTotal + glitch) * 0.85f + nx * ripple
                val dispY = ny * ripple + sin(ox * (0.08f / scale) + time * 3.2f) * (1.2f * density) * pwr

                drawVerts[i * 2] = ox + dispX * factor
                drawVerts[i * 2 + 1] = oy + dispY * factor
            }

            canvas.drawBitmapMesh(patch, meshWidth, meshHeight, drawVerts, 0, null, 0, null)
        } else {
            val bw = bmp.width.toFloat()
            val bh = bmp.height.toFloat()
            val vw = width
            val vh = height

            if (bw != lastBw || bh != lastBh || vw != lastVw || vh != lastVh) {
                recomputeMesh(bmp, bw, bh, vw, vh)
            }

            if (!isDistortionActive) {
                canvas.drawBitmapMesh(bmp, meshWidth, meshHeight, origVerts, 0, null, 0, null)
                return
            }

            val rawTime = (SystemClock.uptimeMillis() - startTime) / 1000f
            val time = rawTime * distortionSpeed
            val pwr = distortionPower

            for (i in 0 until totalPoints) {
                val ox = origVerts[i * 2]
                val oy = origVerts[i * 2 + 1]

                val scanWave1 = sin(oy * 0.035f - time * 4.2f) * (7.5f * density) * pwr
                val scanWave2 = sin(oy * 0.11f + time * 6.5f) * (2.5f * density) * pwr
                val scanTotal = scanWave1 + scanWave2

                val rx = ox - centerX
                val ry = oy - centerY
                val dist = sqrt(rx * rx + ry * ry).coerceAtLeast(1f)
                val nx = rx / dist
                val ny = ry / dist

                val ripple = sin(dist * 0.045f - time * 5.2f) * (6.0f * density) * pwr
                val falloff = exp(-dist / (240f * density))

                val glitchCycle = (rawTime * 4f).toInt() % 13
                val glitch = if (glitchCycle == 0) sin(oy * 0.2f + rawTime * 18f) * (2.0f * density) * pwr else 0f

                drawVerts[i * 2] = ox + (scanTotal + glitch) * 0.85f + nx * ripple * falloff
                drawVerts[i * 2 + 1] = oy + ny * ripple * falloff + sin(ox * 0.035f + time * 3.2f) * (2.5f * density) * falloff * pwr
            }

            canvas.drawBitmapMesh(bmp, meshWidth, meshHeight, drawVerts, 0, null, 0, null)
        }

        if (isDistortionActive) {
            postInvalidateOnAnimation()
        }
    }
}
