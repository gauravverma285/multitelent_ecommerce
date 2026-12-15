import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release signing: android/key.properties (git-ignored; the keystore lives outside the repo).
// Without it, release builds fall back to the debug key (fine locally, rejected by the Play Store).
val keyProps = Properties().apply {
    val f = rootProject.file("key.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
// Local test builds only (`-PlocalCleartext=true`): allow plain HTTP to a development backend,
// use a separate application id and an "(local)" label. Production builds stay HTTPS-only.
val localCleartext = (project.findProperty("localCleartext") as String?) == "true"
// White-label release builds for one store (`-PappId=in.example.shop -PappLabel="Example Shop"`).
// Defaults keep the platform's own id and name. A new app id needs its own Firebase Android app.
val appIdOverride = (project.findProperty("appId") as String?)?.trim()?.takeIf { it.isNotEmpty() }
val appLabelOverride = (project.findProperty("appLabel") as String?)?.trim()?.takeIf { it.isNotEmpty() }
if (appIdOverride != null) {
    require(Regex("^[a-zA-Z][a-zA-Z0-9_]*(\\.[a-zA-Z][a-zA-Z0-9_]*)+$").matches(appIdOverride)) {
        "appId must look like com.example.app, got: $appIdOverride"
    }
}
// Google Play requires new apps and updates to target Android 16 (API 36) from 31 August 2026.
// Pinned so a Flutter upgrade cannot silently change it; raise it when Play raises the floor.
val playTargetSdk = 36

android {
    namespace = "com.commerceplatform.customer_app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = appIdOverride ?: "com.commerceplatform.customer_app"
        minSdk = flutter.minSdkVersion
        targetSdk = maxOf(playTargetSdk, flutter.targetSdkVersion)
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        manifestPlaceholders["appLabel"] =
            (appLabelOverride ?: "Shop") + if (localCleartext) " (local)" else ""
        manifestPlaceholders["usesCleartextTraffic"] = localCleartext.toString()
        if (localCleartext) {
            applicationIdSuffix = ".local"
            versionNameSuffix = "-local"
        }
    }

    signingConfigs {
        if (keyProps.getProperty("storeFile") != null) {
            create("release") {
                storeFile = file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
