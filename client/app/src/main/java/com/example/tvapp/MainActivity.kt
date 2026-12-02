package com.example.tvapp

import android.annotation.SuppressLint
import android.content.Context
import android.content.res.Configuration
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.yandex.mobile.ads.banner.BannerAdEventListener
import com.yandex.mobile.ads.banner.BannerAdSize
import com.yandex.mobile.ads.banner.BannerAdView
import com.yandex.mobile.ads.common.AdRequest
import com.yandex.mobile.ads.common.AdRequestError
import com.yandex.mobile.ads.common.ImpressionData
import com.yandex.mobile.ads.common.InitializationListener
import com.yandex.mobile.ads.common.YandexAds

class MainActivity : ComponentActivity() {
    private lateinit var rootContainer: LinearLayout
    private lateinit var contentContainer: LinearLayout
    private lateinit var playerContainer: FrameLayout
    private lateinit var sidePanel: LinearLayout
    private lateinit var bannerContainer: FrameLayout
    private lateinit var secondaryBannerContainer: FrameLayout
    private lateinit var bannerAdView: BannerAdView
    private lateinit var secondaryBannerAdView: BannerAdView
    private lateinit var loading: View
    private lateinit var loadingText: TextView
    private lateinit var fullscreenButton: ImageButton
    private lateinit var programButton: Button
    private lateinit var playerWebView: WebView

    private var fullscreen = false
    private var secondaryBannerLoaded = false
    private var lastOrientation = Configuration.ORIENTATION_UNDEFINED
    private var primaryBannerFallbackAttempted = false
    private var secondaryBannerFallbackAttempted = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        setContentView(R.layout.activity_main)

        rootContainer = findViewById(R.id.root_container)
        contentContainer = findViewById(R.id.content_container)
        playerContainer = findViewById(R.id.player_container)
        sidePanel = findViewById(R.id.side_panel)
        bannerContainer = findViewById(R.id.banner_container)
        secondaryBannerContainer = findViewById(R.id.banner_container_secondary)
        bannerAdView = findViewById(R.id.banner_ad)
        secondaryBannerAdView = findViewById(R.id.banner_ad_secondary)
        loading = findViewById(R.id.player_loading_container)
        loadingText = findViewById(R.id.player_loading_text)
        fullscreenButton = findViewById(R.id.fullscreen_button)
        programButton = findViewById(R.id.program_button)

        playerWebView = findViewById(R.id.player_webview)
        playerWebView.settings.javaScriptEnabled = true
        playerWebView.settings.mediaPlaybackRequiresUserGesture = false
        playerWebView.settings.domStorageEnabled = true
        playerWebView.webChromeClient = WebChromeClient()
        playerWebView.webViewClient = WebViewClient()
        playerWebView.addJavascriptInterface(PlayerBridge(), "TvApp")
        playerWebView.loadDataWithBaseURL(
            BuildConfig.SERVER_BASE_URL,
            playerHtml(streamUrl()),
            "text/html",
            "UTF-8",
            null
        )

        programButton.setOnClickListener {
            GuideDialog(this).show()
        }
        fullscreenButton.setOnClickListener {
            toggleFullscreen()
        }

        setupAds()
        lastOrientation = resources.configuration.orientation
        updateLayoutForOrientation(reloadBanner = true)
        hideSystemBars()
    }

    private fun setupAds() {
        YandexAds.initialize(this, InitializationListener {})
    }

    private fun fallbackBanner(container: FrameLayout, oldView: BannerAdView, isSecondary: Boolean) {
        container.removeView(oldView)
        oldView.destroy()
        val newView = BannerAdView(this)
        newView.layoutParams = FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT,
            Gravity.CENTER
        )
        container.addView(newView)
        if (isSecondary) {
            secondaryBannerAdView = newView
            secondaryBannerFallbackAttempted = true
        } else {
            bannerAdView = newView
            primaryBannerFallbackAttempted = true
        }
        val metrics = resources.displayMetrics
        val widthPx = resources.getDimensionPixelSize(if (isSecondary) R.dimen.banner_secondary_width else R.dimen.banner_width)
        val heightPx = resources.getDimensionPixelSize(if (isSecondary) R.dimen.banner_secondary_height else R.dimen.banner_height)
        val widthDp = (widthPx / metrics.density).toInt().coerceAtLeast(1)
        val heightDp = (heightPx / metrics.density).toInt().coerceAtLeast(1)
        newView.setAdSize(BannerAdSize.fixed(this, widthDp, heightDp))
        newView.setBannerAdEventListener(createBannerEventListener {})
        newView.loadAd(AdRequest.Builder("demo-banner-yandex").build())
    }

    private fun createBannerEventListener(onFailed: () -> Unit): BannerAdEventListener {
        return object : BannerAdEventListener {
            override fun onAdLoaded() = Unit

            override fun onAdFailedToLoad(error: AdRequestError) {
                AppLogger.e("Ads", "Banner failed to load: code=${error.code}, description=${error.description}")
                onFailed()
            }

            override fun onAdClicked() = Unit

            override fun onImpression(impressionData: ImpressionData?) = Unit
        }
    }

    private fun updateLayoutForOrientation(reloadBanner: Boolean) {
        val isPortrait = resources.configuration.orientation == Configuration.ORIENTATION_PORTRAIT
        contentContainer.orientation = if (isPortrait) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        contentContainer.gravity = Gravity.NO_GRAVITY

        val bannerWidthPx = resources.getDimensionPixelSize(R.dimen.banner_width)
        val bannerHeightPx = resources.getDimensionPixelSize(R.dimen.banner_height)
        val buttonHeightPx = resources.getDimensionPixelSize(
            if (isPortrait) R.dimen.control_button_height else R.dimen.control_button_height_land
        )
        val landMarginPx = resources.getDimensionPixelSize(R.dimen.banner_margin)
        val progWidthPx = resources.getDimensionPixelSize(R.dimen.program_btn_width)

        val playerParams = playerContainer.layoutParams as LinearLayout.LayoutParams
        val sideParams = sidePanel.layoutParams as LinearLayout.LayoutParams
        val contentParams = contentContainer.layoutParams as LinearLayout.LayoutParams
        val bannerParams = bannerContainer.layoutParams as LinearLayout.LayoutParams

        if (isPortrait) {
            sidePanel.setPadding(10, 8, 10, 4)
            sidePanel.gravity = Gravity.CENTER_HORIZONTAL

            playerParams.width = ViewGroup.LayoutParams.MATCH_PARENT
            playerParams.height = ViewGroup.LayoutParams.WRAP_CONTENT
            playerParams.weight = 0f

            sideParams.width = ViewGroup.LayoutParams.MATCH_PARENT
            sideParams.height = ViewGroup.LayoutParams.WRAP_CONTENT

            val progParams = programButton.layoutParams as LinearLayout.LayoutParams
            progParams.width = progWidthPx
            progParams.height = buttonHeightPx
            progParams.weight = 0f
            progParams.bottomMargin = landMarginPx
            progParams.marginStart = 0
            progParams.gravity = Gravity.CENTER_HORIZONTAL
            programButton.layoutParams = progParams

            bannerParams.gravity = Gravity.CENTER_HORIZONTAL
        } else {
            sidePanel.setPadding(2, 4, 2, 4)
            sidePanel.gravity = Gravity.CENTER_HORIZONTAL

            playerParams.width = 0
            playerParams.height = ViewGroup.LayoutParams.MATCH_PARENT
            playerParams.weight = 1f

            sideParams.width = resources.getDimensionPixelSize(R.dimen.side_panel_width)
            sideParams.height = ViewGroup.LayoutParams.MATCH_PARENT

            val progParams = programButton.layoutParams as LinearLayout.LayoutParams
            progParams.width = ViewGroup.LayoutParams.MATCH_PARENT
            progParams.height = buttonHeightPx
            progParams.weight = 0f
            progParams.bottomMargin = landMarginPx
            progParams.marginStart = 0
            progParams.gravity = Gravity.CENTER_HORIZONTAL
            programButton.layoutParams = progParams

            bannerParams.gravity = Gravity.CENTER_HORIZONTAL
        }

        playerContainer.layoutParams = playerParams
        sidePanel.layoutParams = sideParams
        sidePanel.visibility = View.VISIBLE
        contentParams.width = ViewGroup.LayoutParams.MATCH_PARENT
        contentParams.height = if (isPortrait) ViewGroup.LayoutParams.WRAP_CONTENT else ViewGroup.LayoutParams.MATCH_PARENT
        contentContainer.layoutParams = contentParams
        bannerParams.width = bannerWidthPx
        bannerParams.height = bannerHeightPx
        bannerContainer.layoutParams = bannerParams
        bannerContainer.visibility = View.VISIBLE

        updateBannerSize(reloadBanner)
        if (isPortrait) {
            applyPlayerAspectRatio(reloadBanner)
        } else {
            updateSecondaryBannerVisibility(reloadBanner)
        }
    }

    private fun applyPlayerAspectRatio(reloadBanner: Boolean) {
        val isPortrait = resources.configuration.orientation == Configuration.ORIENTATION_PORTRAIT
        if (!isPortrait) {
            updateSecondaryBannerVisibility(reloadBanner)
            return
        }
        playerContainer.post {
            val width = playerContainer.width
            if (width <= 0) {
                return@post
            }
            val targetHeight = (width * 9f / 16f).toInt()
            val params = playerContainer.layoutParams
            if (params.height != targetHeight) {
                params.height = targetHeight
                playerContainer.layoutParams = params
            }
            updateSecondaryBannerVisibility(reloadBanner)
        }
    }

    private fun updateBannerSize(reload: Boolean) {
        val metrics = resources.displayMetrics
        val widthPx = resources.getDimensionPixelSize(R.dimen.banner_width)
        val heightPx = resources.getDimensionPixelSize(R.dimen.banner_height)
        val widthDp = (widthPx / metrics.density).toInt().coerceAtLeast(1)
        val heightDp = (heightPx / metrics.density).toInt().coerceAtLeast(1)

        if (reload) {
            bannerContainer.removeAllViews()
            bannerAdView.destroy()
            bannerAdView = BannerAdView(this).apply {
                layoutParams = FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    Gravity.CENTER
                )
            }
            bannerContainer.addView(bannerAdView)
            bannerAdView.setBannerAdEventListener(createBannerEventListener {
                if (!primaryBannerFallbackAttempted && (BuildConfig.DEBUG || BuildConfig.USE_TEST_ADS)) {
                    fallbackBanner(bannerContainer, bannerAdView, false)
                }
            })
            primaryBannerFallbackAttempted = false
            bannerAdView.setAdSize(BannerAdSize.fixed(this, widthDp, heightDp))
            val adUnit = if (BuildConfig.USE_TEST_ADS) "demo-banner-yandex" else getString(R.string.yandex_ads_unit_id)
            val request = AdRequest.Builder(adUnit).build()
            bannerAdView.loadAd(request)
        }
    }

    private fun updateSecondaryBannerVisibility(reload: Boolean) {
        val isLandscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        if (!isLandscape) {
            secondaryBannerContainer.visibility = View.GONE
            return
        }
        val rootHeight = rootContainer.height
        val contentHeight = contentContainer.height
        if (rootHeight <= 0 || contentHeight <= 0) {
            secondaryBannerContainer.visibility = View.GONE
            return
        }
        val bannerHeight = resources.getDimensionPixelSize(R.dimen.banner_secondary_height)
        val margin = resources.getDimensionPixelSize(R.dimen.banner_margin)
        val shouldShow = rootHeight - contentHeight >= bannerHeight + margin * 2
        secondaryBannerContainer.visibility = if (shouldShow) View.VISIBLE else View.GONE
        if (shouldShow) {
            updateSecondaryBannerSize(reload || !secondaryBannerLoaded)
            secondaryBannerLoaded = true
        }
    }

    private fun updateSecondaryBannerSize(reload: Boolean) {
        val metrics = resources.displayMetrics
        val widthPx = resources.getDimensionPixelSize(R.dimen.banner_secondary_width)
        val heightPx = resources.getDimensionPixelSize(R.dimen.banner_secondary_height)
        val widthDp = (widthPx / metrics.density).toInt().coerceAtLeast(1)
        val heightDp = (heightPx / metrics.density).toInt().coerceAtLeast(1)
        val params = secondaryBannerContainer.layoutParams as LinearLayout.LayoutParams
        params.width = widthPx
        params.height = heightPx
        params.gravity = Gravity.CENTER_HORIZONTAL
        secondaryBannerContainer.layoutParams = params

        if (reload) {
            secondaryBannerContainer.removeAllViews()
            secondaryBannerAdView.destroy()
            secondaryBannerAdView = BannerAdView(this).apply {
                layoutParams = FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    Gravity.CENTER
                )
            }
            secondaryBannerContainer.addView(secondaryBannerAdView)
            secondaryBannerAdView.setBannerAdEventListener(createBannerEventListener {
                if (!secondaryBannerFallbackAttempted && (BuildConfig.DEBUG || BuildConfig.USE_TEST_ADS)) {
                    fallbackBanner(secondaryBannerContainer, secondaryBannerAdView, true)
                }
            })
            secondaryBannerFallbackAttempted = false
            secondaryBannerAdView.setAdSize(BannerAdSize.fixed(this, widthDp, heightDp))
            val adUnit = if (BuildConfig.USE_TEST_ADS) "demo-banner-yandex" else getString(R.string.yandex_ads_secondary_unit_id)
            val request = AdRequest.Builder(adUnit).build()
            secondaryBannerAdView.loadAd(request)
        }
    }

    private fun toggleFullscreen() {
        fullscreen = !fullscreen
        fullscreenButton.setImageResource(if (fullscreen) R.drawable.ic_fullscreen_exit else R.drawable.ic_fullscreen)

        val controller = WindowInsetsControllerCompat(window, window.decorView)
        if (fullscreen) {
            controller.hide(WindowInsetsCompat.Type.systemBars())
            sidePanel.visibility = View.GONE
            secondaryBannerContainer.visibility = View.GONE

            val playerParams = playerContainer.layoutParams as LinearLayout.LayoutParams
            playerParams.width = ViewGroup.LayoutParams.MATCH_PARENT
            playerParams.height = ViewGroup.LayoutParams.MATCH_PARENT
            playerParams.weight = 0f
            playerContainer.layoutParams = playerParams

            val contentParams = contentContainer.layoutParams as LinearLayout.LayoutParams
            contentParams.width = ViewGroup.LayoutParams.MATCH_PARENT
            contentParams.height = ViewGroup.LayoutParams.MATCH_PARENT
            contentContainer.layoutParams = contentParams
        } else {
            controller.show(WindowInsetsCompat.Type.systemBars())
            updateLayoutForOrientation(reloadBanner = false)
        }
    }

    private fun hideSystemBars() {
        WindowInsetsControllerCompat(window, rootContainer).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior =
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            hideSystemBars()
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        val orientationChanged = lastOrientation != newConfig.orientation
        lastOrientation = newConfig.orientation
        updateLayoutForOrientation(reloadBanner = orientationChanged)
    }

    private fun streamUrl(): String = BuildConfig.SERVER_BASE_URL.trimEnd('/') + "/live/index.m3u8"

    private fun playerHtml(streamUrl: String): String {
        val script = assets.open("hls.min.js").bufferedReader().use { it.readText() }
        val safeUrl = streamUrl.replace("\\", "\\\\").replace("\"", "\\\"")
        return """
            <!DOCTYPE html>
            <html>
            <head>
              <meta name="viewport" content="width=device-width, initial-scale=1.0">
              <style>
                html, body, video { margin: 0; width: 100%; height: 100%; background: #000; }
                video { object-fit: contain; }
                video::-webkit-media-controls { display: none !important; }
              </style>
              <script>$script</script>
            </head>
            <body>
              <video id="video" autoplay playsinline webkit-playsinline></video>
              <script>
                var video = document.getElementById('video');
                var url = "$safeUrl";
                var tries = 0;
                function fail() { TvApp.onFailed(); }
                function start() {
                  var hls = new Hls({ liveDurationInfinity: true });
                  hls.loadSource(url);
                  hls.attachMedia(video);
                  hls.on(Hls.Events.MANIFEST_PARSED, function () {
                    video.play();
                  });
                  hls.on(Hls.Events.ERROR, function (_, data) {
                    if (!data || !data.fatal) return;
                    hls.destroy();
                    tries += 1;
                    if (tries < 20) setTimeout(start, 3000);
                    else fail();
                  });
                }
                if (window.Hls && Hls.isSupported()) {
                  video.addEventListener('playing', function () { TvApp.onPlaying(); });
                  start();
                } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
                  video.src = url;
                  video.addEventListener('playing', function () { TvApp.onPlaying(); });
                  video.addEventListener('error', fail);
                  video.play();
                } else {
                  fail();
                }
              </script>
            </body>
            </html>
        """.trimIndent()
    }

    private inner class PlayerBridge {
        @JavascriptInterface
        fun onPlaying() {
            runOnUiThread { loading.visibility = View.GONE }
        }

        @JavascriptInterface
        fun onFailed() {
            runOnUiThread {
                loading.visibility = View.VISIBLE
                loadingText.text = getString(R.string.channel_unavailable)
            }
        }
    }

    override fun onDestroy() {
        bannerAdView.destroy()
        secondaryBannerAdView.destroy()
        super.onDestroy()
    }
}
