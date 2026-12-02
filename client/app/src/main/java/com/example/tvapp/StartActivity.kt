package com.example.tvapp

import android.animation.ValueAnimator
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import android.widget.Button
import android.widget.ImageView
import android.widget.TextView
import androidx.activity.ComponentActivity
import com.yandex.mobile.ads.appopenad.AppOpenAd
import com.yandex.mobile.ads.appopenad.AppOpenAdEventListener
import com.yandex.mobile.ads.appopenad.AppOpenAdLoadListener
import com.yandex.mobile.ads.appopenad.AppOpenAdLoader
import com.yandex.mobile.ads.common.AdError
import com.yandex.mobile.ads.common.AdRequest
import com.yandex.mobile.ads.common.AdRequestError
import com.yandex.mobile.ads.common.ImpressionData
import com.yandex.mobile.ads.common.InitializationListener
import com.yandex.mobile.ads.common.YandexAds
import com.yandex.mobile.ads.interstitial.InterstitialAd
import com.yandex.mobile.ads.interstitial.InterstitialAdEventListener
import com.yandex.mobile.ads.interstitial.InterstitialAdLoadListener
import com.yandex.mobile.ads.interstitial.InterstitialAdLoader
import kotlin.math.cos
import kotlin.math.sin

class StartActivity : ComponentActivity() {
    private var interstitialAdLoader: InterstitialAdLoader? = null
    private var appOpenAdLoader: AppOpenAdLoader? = null
    private var loadedInterstitialAd: InterstitialAd? = null
    private var loadedAppOpenAd: AppOpenAd? = null
    private var isAdLoading = false
    private var waiting = false
    private val handler = Handler(Looper.getMainLooper())
    private var timeoutRunnable: Runnable? = null

    private var artEye: WaveDistortionImageView? = null
    private var artTv: WaveDistortionImageView? = null
    private var artBacking: ImageView? = null
    private var eyeAnimator: ValueAnimator? = null
    private var backingAnimator: ValueAnimator? = null
    private var flickerFactor = 1.0f
    private val flickerRunnable = object : Runnable {
        override fun run() {
            if (isFinishing || isDestroyed) return
            val shouldFlicker = Math.random() < 0.35
            if (shouldFlicker) {
                flickerFactor = (0.12f + Math.random() * 0.25f).toFloat()
                handler.postDelayed({
                    flickerFactor = 1.0f
                    if (!isFinishing && !isDestroyed) {
                        val nextDelay = 800L + (Math.random() * 2500L).toLong()
                        handler.postDelayed(this, nextDelay)
                    }
                }, 75L)
            } else {
                val nextDelay = 1200L + (Math.random() * 2600L).toLong()
                handler.postDelayed(this, nextDelay)
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_start)

        findViewById<TextView>(R.id.build_text).text = getString(R.string.build_label, BuildConfig.VERSION_NAME)
        findViewById<Button>(R.id.watch_button).setOnClickListener { onWatch() }
        findViewById<Button>(R.id.program_button).setOnClickListener {
            GuideDialog(this).show()
        }
        findViewById<Button>(R.id.disable_ads_button).setOnClickListener {
            AlertDialog.Builder(this)
                .setMessage(R.string.ads_disable_in_progress)
                .setPositiveButton(android.R.string.ok, null)
                .show()
        }

        YandexAds.initialize(this, InitializationListener {})

        setupArtAnimations()

        if (savedInstanceState == null && !shownThisProcess) {
            loadAds()
        }
    }

    private fun setupArtAnimations() {
        artEye = findViewById(R.id.art_eye)
        artEye?.isKinescopeMode = false
        artEye?.distortionPower = 0.22f
        artEye?.distortionSpeed = 0.35f

        artTv = findViewById(R.id.art_tv)
        artTv?.isKinescopeMode = true
        artTv?.distortionPower = 1.0f

        artBacking = findViewById(R.id.art_backing)

        artEye?.post {
            artEye?.let { eye ->
                eye.pivotX = eye.width * 0.49f
                eye.pivotY = eye.height * 0.42f
            }
        }

        eyeAnimator = ValueAnimator.ofFloat(0f, (2.0 * Math.PI).toFloat()).apply {
            duration = 4500L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.RESTART
            addUpdateListener { anim ->
                if (isFinishing || isDestroyed) return@addUpdateListener
                val rad = anim.animatedValue as Float
                artEye?.let { eye ->
                    eye.scaleX = 1.0f + 0.04f * sin(rad)
                    eye.scaleY = 1.0f + 0.05f * cos(rad * 0.85f)
                    eye.rotation = 1.6f * sin(rad * 1.15f)
                    eye.translationX = 5f * cos(rad)
                    eye.translationY = 3.5f * sin(rad * 0.9f)
                }
            }
        }

        backingAnimator = ValueAnimator.ofFloat(0.4f, 1.0f).apply {
            duration = 1300L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            addUpdateListener { anim ->
                if (isFinishing || isDestroyed) return@addUpdateListener
                val base = anim.animatedValue as Float
                artBacking?.alpha = base * flickerFactor
            }
        }
    }

    private fun startArtAnimations() {
        artEye?.startDistortion()
        artTv?.startDistortion()
        if (eyeAnimator?.isStarted != true) {
            eyeAnimator?.start()
        }
        if (backingAnimator?.isStarted != true) {
            backingAnimator?.start()
        }
        handler.removeCallbacks(flickerRunnable)
        handler.postDelayed(flickerRunnable, 1000L)
    }

    private fun stopArtAnimations() {
        artEye?.stopDistortion()
        artTv?.stopDistortion()
        eyeAnimator?.cancel()
        backingAnimator?.cancel()
        handler.removeCallbacks(flickerRunnable)
    }

    override fun onStart() {
        super.onStart()
        startArtAnimations()
    }

    override fun onStop() {
        stopArtAnimations()
        super.onStop()
    }

    private fun onWatch() {
        if (showLoadedAd()) {
            waiting = true
            return
        }
        if (isAdLoading) {
            waiting = true
            val runnable = Runnable { openPlayer() }
            timeoutRunnable = runnable
            handler.postDelayed(runnable, 2000L)
            return
        }
        openPlayer()
    }

    private fun showLoadedAd(): Boolean {
        cancelTimeout()
        val openAd = loadedAppOpenAd
        if (openAd != null) {
            loadedAppOpenAd = null
            openAd.show(this)
            return true
        }
        val interstitial = loadedInterstitialAd
        if (interstitial != null) {
            loadedInterstitialAd = null
            interstitial.show(this)
            return true
        }
        return false
    }

    private fun cancelTimeout() {
        timeoutRunnable?.let { handler.removeCallbacks(it) }
        timeoutRunnable = null
    }

    private fun loadAds() {
        if (isAdLoading || loadedAppOpenAd != null || loadedInterstitialAd != null) return
        isAdLoading = true
        val openAdUnitId = getString(R.string.yandex_ads_interstitial_unit_id)
        val fullscreenUnitId = getString(R.string.yandex_ads_fullscreen_unit_id)
        loadAppOpen(openAdUnitId) {
            loadInterstitial(openAdUnitId) {
                if (fullscreenUnitId != openAdUnitId) {
                    loadInterstitial(fullscreenUnitId) { loadDemoFallback() }
                } else {
                    loadDemoFallback()
                }
            }
        }
    }

    private fun loadDemoFallback() {
        if (BuildConfig.DEBUG || BuildConfig.USE_TEST_ADS) {
            loadAppOpen("demo-appopenad-yandex") {
                loadInterstitial("demo-interstitial-yandex") {
                    isAdLoading = false
                    if (waiting) openPlayer()
                }
            }
        } else {
            isAdLoading = false
            if (waiting) openPlayer()
        }
    }

    private fun loadAppOpen(unitId: String, onFailed: () -> Unit) {
        val loader = AppOpenAdLoader(this)
        appOpenAdLoader = loader
        loader.loadAd(AdRequest.Builder(unitId).build(), object : AppOpenAdLoadListener {
            override fun onAdLoaded(appOpenAd: AppOpenAd) {
                isAdLoading = false
                loadedAppOpenAd = appOpenAd
                appOpenAd.setAdEventListener(object : AppOpenAdEventListener {
                    override fun onAdShown() { shownThisProcess = true }
                    override fun onAdFailedToShow(adError: AdError) {
                        AppLogger.e("Ads", "AppOpenAd failed to show: ${adError.description}")
                        openPlayer()
                    }
                    override fun onAdDismissed() { openPlayer() }
                    override fun onAdClicked() = Unit
                    override fun onAdImpression(impressionData: ImpressionData?) = Unit
                })
                if (waiting) {
                    showLoadedAd()
                }
            }

            override fun onAdFailedToLoad(error: AdRequestError) {
                AppLogger.e("Ads", "AppOpenAd failed: unit=$unitId, code=${error.code}, msg=${error.description}")
                onFailed()
            }
        })
    }

    private fun loadInterstitial(unitId: String, onFailed: () -> Unit) {
        val loader = InterstitialAdLoader(this)
        interstitialAdLoader = loader
        loader.loadAd(AdRequest.Builder(unitId).build(), object : InterstitialAdLoadListener {
            override fun onAdLoaded(interstitialAd: InterstitialAd) {
                isAdLoading = false
                loadedInterstitialAd = interstitialAd
                interstitialAd.setAdEventListener(object : InterstitialAdEventListener {
                    override fun onAdShown() { shownThisProcess = true }
                    override fun onAdFailedToShow(adError: AdError) {
                        AppLogger.e("Ads", "InterstitialAd failed to show: ${adError.description}")
                        openPlayer()
                    }
                    override fun onAdDismissed() { openPlayer() }
                    override fun onAdClicked() = Unit
                    override fun onAdImpression(impressionData: ImpressionData?) = Unit
                })
                if (waiting) {
                    showLoadedAd()
                }
            }

            override fun onAdFailedToLoad(error: AdRequestError) {
                AppLogger.e("Ads", "InterstitialAd failed: unit=$unitId, code=${error.code}, msg=${error.description}")
                onFailed()
            }
        })
    }

    private fun openPlayer() {
        cancelTimeout()
        waiting = false
        if (isFinishing || isDestroyed) return
        startActivity(Intent(this, MainActivity::class.java))
    }

    override fun onDestroy() {
        cancelTimeout()
        stopArtAnimations()
        artEye = null
        artTv = null
        artBacking = null
        eyeAnimator = null
        backingAnimator = null
        interstitialAdLoader?.cancelLoading()
        appOpenAdLoader?.cancelLoading()
        interstitialAdLoader = null
        appOpenAdLoader = null
        loadedInterstitialAd = null
        loadedAppOpenAd = null
        super.onDestroy()
    }

    companion object {
        private var shownThisProcess = false
    }
}
