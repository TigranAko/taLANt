import org.gradle.api.tasks.Sync

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val gamesDir = rootProject.projectDir.parentFile.resolve("Games")
val generatedPythonDir = layout.buildDirectory.dir("generated/chaquopy/python")
val generatedAssetsDir = layout.buildDirectory.dir("generated/gamesAssets")
val releaseKeystorePath = System.getenv("ANDROID_KEYSTORE_PATH")
val hasReleaseKeystore = !releaseKeystorePath.isNullOrBlank()

val preparePythonSources by tasks.registering(Sync::class) {
    group = "build"
    description = "Copies Python runtime sources from Games/ for Chaquopy"
    from(gamesDir) {
        include(
            "server.py",
            "auth.py",
            "android_bridge.py",
            "snake-survival/server.py",
            "snake-survival/bots.py",
            "snake-survival/simulation.py",
            "tanki/server.py",
            "tanki/bots.py",
            "tanki/sim.py",
            "sea-battle/server.py",
            "chess/server.py",
        )
    }
    into(generatedPythonDir)
}

val prepareGameAssets by tasks.registering(Sync::class) {
    group = "build"
    description = "Copies browser game runtime assets from Games/ into APK assets"
    from(gamesDir) {
        include(
            "static/index.html",
            "static/account.js",
            "static/favicon.ico",
            "snake-survival/static/**",
            "tanki/static/**",
            "sea-battle/index.html",
            "sea-battle/app.js",
            "sea-battle/style.css",
            "chess/index.html",
            "chess/app.js",
            "chess/engine.js",
            "chess/style.css",
            "solitaire-web/index.html",
            "solitaire-web/game.js",
            "solitaire-web/style.css",
            "hill-climb/index.html",
            "subway-runner/index.html",
        )
        exclude(
            "**/__pycache__/**",
            "**/*.pyc",
            "**/tests/**",
            "**/data/**",
            "**/record.json",
            "**/solitaire/**",
        )
    }
    into(generatedAssetsDir.map { it.dir("games") })

}

val preparePythonAssets by tasks.registering(Sync::class) {
    group = "build"
    description = "Copies Python runtime sources into APK assets for filesystem loading"
    from(gamesDir) {
        include(
            "server.py",
            "auth.py",
            "android_bridge.py",
            "snake-survival/server.py",
            "snake-survival/bots.py",
            "snake-survival/simulation.py",
            "tanki/server.py",
            "tanki/bots.py",
            "tanki/sim.py",
            "sea-battle/server.py",
            "chess/server.py",
        )
    }
    into(generatedAssetsDir.map { it.dir("games-src") })
}

tasks.named("preBuild") {
    dependsOn(preparePythonSources, prepareGameAssets, preparePythonAssets)
}

tasks.matching {
    it.name.startsWith("merge") && it.name.endsWith("PythonSources")
}.configureEach {
    dependsOn(preparePythonSources)
}

tasks.matching {
    it.name.startsWith("merge") && it.name.endsWith("Assets")
}.configureEach {
    dependsOn(prepareGameAssets, preparePythonAssets)
}

android {
    namespace = "ru.talant.gameslan"
    compileSdk = 34

    defaultConfig {
        applicationId = "ru.talant.gameslan"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"

        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
        }
    }

    signingConfigs {
        create("release") {
            if (hasReleaseKeystore) {
                storeFile = file(releaseKeystorePath!!)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            if (hasReleaseKeystore) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(layout.buildDirectory.dir("generated/gamesAssets"))
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.10"
        buildPython("python3")
        pip {
            // Third-party Python packages are not required.
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(generatedPythonDir)
        }
    }
}
