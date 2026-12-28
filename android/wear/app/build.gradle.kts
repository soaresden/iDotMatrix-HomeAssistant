plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "org.idotmatrix.watch"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.idotmatrix.watch"
        minSdk = 30 // Wear OS 3
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
// No library: the framework's own views, so the app stays small and builds offline.
