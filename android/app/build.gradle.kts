plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// The on-device model behind the Offline screen: its native bridge, its Kotlin front and llama.cpp
// are built from the Pocket AI project, not copied into this one.
val pocketAi = (findProperty("pocketAiDir") as String?) ?: "D:/salavage/pocket-ai"

android {
    namespace = "com.cyberdeck.dispatch"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.cyberdeck.dispatch"
        minSdk = 26
        targetSdk = 36
        versionCode = 20
        versionName = "3.5"
        // The model engine is native code, built for 64-bit ARM phones only.
        //noinspection ChromeOsAbiSupport
        ndk { abiFilters += "arm64-v8a" }
        externalNativeBuild {
            cmake {
                // Release even in the debug APK: an unoptimised llama.cpp is about ten times slower.
                arguments += listOf("-DCMAKE_BUILD_TYPE=Release", "-DANDROID_STL=c++_shared")
            }
        }
    }

    ndkVersion = "28.2.13676358"
    externalNativeBuild { cmake { path = file("$pocketAi/android/engine/cpp/CMakeLists.txt"); version = "3.22.1" } }
    sourceSets["main"].java.srcDir("$pocketAi/android/engine/java")
    // The engine for this phone's processor is found at run time by looking through the app's native
    // library folder, so the libraries have to be unpacked at install time, not left inside the APK.
    packaging { jniLibs { useLegacyPackaging = true } }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

// No Java or Kotlin libraries in the app: it uses the Android framework and the Kotlin standard library only.
// Its one native library is the model engine above (llama.cpp).
dependencies {
    testImplementation("junit:junit:4.13.2")
    // the real org.json for unit tests: android.jar only has stubs
    testImplementation("org.json:json:20240303")
}
