plugins {
    id("com.android.application") version "8.7.0"
}

android {
    namespace = "com.rededragon.dragonmacro"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.rededragon.dragonmacro"
        minSdk = 26
        targetSdk = 34
        versionCode = 100
        versionName = "1.0.0"
    }

    sourceSets {
        getByName("main") {
            manifest.srcFile("AndroidManifest.xml")
            java.setSrcDirs(listOf("src"))
            res.setSrcDirs(listOf("res"))
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
}
