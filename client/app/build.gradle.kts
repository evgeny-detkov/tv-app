plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.tvapp"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.example.tvapp"
        minSdk = 21
        targetSdk = 36
        versionCode = 1
        versionName = "1.0.0"
        buildConfigField("String", "SERVER_BASE_URL", "\"http://localhost:8073\"")
        resValue("string", "yandex_ads_unit_id", "demo-banner-yandex")
        resValue("string", "yandex_ads_secondary_unit_id", "demo-banner-yandex")
        resValue("string", "yandex_ads_interstitial_unit_id", "demo-appopenad-yandex")
        resValue("string", "yandex_ads_fullscreen_unit_id", "demo-interstitial-yandex")
        buildConfigField("boolean", "USE_TEST_ADS", "true")
        buildConfigField("boolean", "LOGGING_ENABLED", "false")
    }

    buildTypes {
        debug {
            buildConfigField("boolean", "USE_TEST_ADS", "true")
            buildConfigField("boolean", "LOGGING_ENABLED", "true")
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            buildConfigField("boolean", "USE_TEST_ADS", "true")
            buildConfigField("boolean", "LOGGING_ENABLED", "false")
        }
        create("qa") {
            initWith(getByName("release"))
            matchingFallbacks += listOf("release")
            isDebuggable = true
            signingConfig = signingConfigs.getByName("debug")
            versionNameSuffix = "-qa"
            resValue("string", "yandex_ads_unit_id", "demo-banner-yandex")
            resValue("string", "yandex_ads_secondary_unit_id", "demo-banner-yandex")
            resValue("string", "yandex_ads_interstitial_unit_id", "demo-appopenad-yandex")
            resValue("string", "yandex_ads_fullscreen_unit_id", "demo-interstitial-yandex")
            buildConfigField("boolean", "USE_TEST_ADS", "true")
            buildConfigField("boolean", "LOGGING_ENABLED", "true")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    kotlinOptions {
        jvmTarget = "11"
    }
    buildFeatures {
        buildConfig = true
    }
}

androidComponents {
    onVariants { variant ->
        variant.outputs.forEach { output ->
            (output as com.android.build.api.variant.impl.VariantOutputImpl)
                .outputFileName
                .set("TvApp.apk")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.10.1")
    implementation("androidx.activity:activity-ktx:1.8.0")
    implementation("com.yandex.android:mobileads:8.7.0")
}
