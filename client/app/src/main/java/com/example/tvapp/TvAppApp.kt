package com.example.tvapp

import android.app.Application
import com.yandex.mobile.ads.common.InitializationListener
import com.yandex.mobile.ads.common.YandexAds

class TvAppApp : Application() {
    override fun onCreate() {
        super.onCreate()
        YandexAds.initialize(this, InitializationListener {})
    }
}
