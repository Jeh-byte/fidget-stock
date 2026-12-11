#!/usr/bin/env bash
# Smoke test on a running emulator: install, launch, check the app stays up, check Back leaves
# the app from the main screen, and look for JavaScript errors.
# Usage: scripts/android-smoke.sh <apk> <outdir>
set -euo pipefail
APK="$1"; OUT="$2"; PKG=io.github.jehbyte.fidgetstock
mkdir -p "$OUT"
fail() { echo "SMOKE FAIL: $*"; adb logcat -d > "$OUT/logcat.txt" || true; exit 1; }
shot() { adb exec-out screencap -p > "$OUT/$1.png"; }
focused() { adb shell dumpsys window | grep -E 'mCurrentFocus|mFocusedApp' | grep -q "$PKG"; }

adb install -r "$APK"
adb shell dumpsys package "$PKG" | grep -E 'versionCode|versionName'
adb logcat -c
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 >/dev/null
sleep 20
shot 1-launch
adb shell pidof "$PKG" >/dev/null || fail "app is not running after launch"
focused || fail "app is not in the foreground after launch"
sleep 25
shot 2-after-sync-attempt
adb shell pidof "$PKG" >/dev/null || fail "app died while trying to sync"

adb shell input keyevent KEYCODE_BACK; sleep 3
adb shell input keyevent KEYCODE_BACK; sleep 3
focused && fail "Back from the main screen should leave the app"

adb logcat -d > "$OUT/logcat.txt"
if grep -E 'E Capacitor/Console: File: https://localhost/' "$OUT/logcat.txt"; then fail "JavaScript errors in logcat"; fi
echo "SMOKE PASS"
