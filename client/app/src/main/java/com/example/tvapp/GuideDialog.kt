package com.example.tvapp

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.text.style.StyleSpan
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.widget.ImageButton
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

class GuideDialog(context: Context) : Dialog(context, android.R.style.Theme_Black_NoTitleBar_Fullscreen) {
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestWindowFeature(Window.FEATURE_NO_TITLE)
        setContentView(R.layout.dialog_program_guide)

        window?.let { win ->
            win.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            win.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }

        findViewById<ImageButton>(R.id.dialog_guide_close).setOnClickListener {
            dismiss()
        }

        loadGuide()
    }

    private fun loadGuide() {
        val progressBar = findViewById<ProgressBar>(R.id.dialog_guide_progress)
        val statusText = findViewById<TextView>(R.id.dialog_guide_status)
        val scrollView = findViewById<ScrollView>(R.id.dialog_guide_scroll)
        val contentText = findViewById<TextView>(R.id.dialog_guide_content)

        progressBar.visibility = View.VISIBLE
        statusText.visibility = View.GONE
        scrollView.visibility = View.GONE

        val url = BuildConfig.SERVER_BASE_URL.trimEnd('/') + "/api/guide"

        executor.execute {
            val result = runCatching { fetchGuideData(url) }
            mainHandler.post {
                if (!isShowing) return@post
                progressBar.visibility = View.GONE
                result.onSuccess { text ->
                    if (text.isEmpty()) {
                        statusText.text = context.getString(R.string.guide_empty)
                        statusText.visibility = View.VISIBLE
                    } else {
                        contentText.text = text
                        scrollView.visibility = View.VISIBLE
                    }
                }.onFailure {
                    statusText.text = context.getString(R.string.guide_failed)
                    statusText.visibility = View.VISIBLE
                }
            }
        }
    }

    private fun fetchGuideData(url: String): CharSequence {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.connectTimeout = 8000
        connection.readTimeout = 8000
        connection.inputStream.bufferedReader().use { reader ->
            val payload = JSONObject(reader.readText())
            val items = payload.getJSONArray("items")
            if (items.length() == 0) return ""
            val builder = SpannableStringBuilder()
            for (index in 0 until items.length()) {
                val item = items.getJSONObject(index)
                val rawDate = item.optString("starts_at", "")
                val time = formatStartsAt(rawDate)
                val title = item.optString("title", "")
                val season = item.optString("season", "")
                val label = item.optString("label", "")
                val display = item.optString("display", "")

                if (time.isNotEmpty()) {
                    val timeStart = builder.length
                    builder.append(time)
                    val timeEnd = builder.length
                    builder.setSpan(ForegroundColorSpan(Color.parseColor("#F472B6")), timeStart, timeEnd, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                    builder.setSpan(StyleSpan(Typeface.BOLD), timeStart, timeEnd, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                    builder.append("   ")
                }

                val titleStart = builder.length
                builder.append(display.ifEmpty { title })
                val titleEnd = builder.length
                builder.setSpan(ForegroundColorSpan(Color.WHITE), titleStart, titleEnd, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                builder.setSpan(StyleSpan(Typeface.BOLD), titleStart, titleEnd, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)

                if (display.isEmpty() && (season.isNotEmpty() || label.isNotEmpty())) {
                    val metaStart = builder.length
                    if (season.isNotEmpty()) builder.append(" • ").append(season)
                    if (label.isNotEmpty()) builder.append(" • ").append(label)
                    val metaEnd = builder.length
                    builder.setSpan(ForegroundColorSpan(Color.parseColor("#CBD5E1")), metaStart, metaEnd, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                }

                if (index < items.length() - 1) {
                    builder.append("\n\n")
                }
            }
            return builder
        }
    }

    private fun formatStartsAt(raw: String): String {
        if (raw.length >= 16) {
            val timePart = raw.substring(11, 16)
            val datePart = raw.substring(8, 10) + "." + raw.substring(5, 7)
            return "$timePart ($datePart)"
        }
        return raw.replace('T', ' ').take(16)
    }

    override fun onStop() {
        executor.shutdownNow()
        super.onStop()
    }
}
