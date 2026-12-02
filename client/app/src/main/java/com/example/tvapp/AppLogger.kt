package com.example.tvapp

import android.util.Log

object AppLogger {
    fun d(tag: String, message: String) {
        if (BuildConfig.LOGGING_ENABLED) {
            Log.i(tag, message)
        }
    }

    fun e(tag: String, message: String) {
        if (BuildConfig.LOGGING_ENABLED) {
            Log.e(tag, message)
        }
    }
}
