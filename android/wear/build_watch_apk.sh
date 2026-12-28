#!/bin/bash
# Builds android/dist/PixelStudioWatch.apk, the Wear OS app (debug-signed, installed with adb).
# Linux or WSL, with the Android SDK in $ANDROID_HOME (default ~/android-sdk) and Gradle 8.10.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
work="${PIXELWATCH_WORK:-$HOME/build/pixelwatch}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
gradle="${GRADLE:-$HOME/gradle-8.10.2/bin/gradle}"
mkdir -p "$work"
rsync -a --delete --exclude build --exclude .gradle "$repo/android/wear/" "$work/"
echo "sdk.dir=$ANDROID_HOME" > "$work/local.properties"
(cd "$work" && "$gradle" --no-daemon -q assembleDebug)
mkdir -p "$repo/android/dist"
cp "$work/app/build/outputs/apk/debug/app-debug.apk" "$repo/android/dist/PixelStudioWatch.apk"
ls -la "$repo/android/dist/PixelStudioWatch.apk"
