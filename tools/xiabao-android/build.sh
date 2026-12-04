#!/usr/bin/env bash
# 打包「蝦爆」Android APP（不需要 Android Studio）。
# 需要：JDK 17+、aapt、dalvik-exchange(dx)、zipalign、apksigner（Ubuntu: apt install aapt dalvik-exchange zipalign apksigner）
# 和 Android 平台 jar（預設用 Maven Central 上的 Robolectric android-all 14，會自動下載）。
# 簽章金鑰：XIABAO_KEYSTORE（.p12）＋ XIABAO_KEYPASS。金鑰不要放進 Git；同一把金鑰才能「更新」已安裝的 APP。
set -euo pipefail
cd "$(dirname "$0")"
OUT=build; DIST=dist
ANDROID_JAR=${ANDROID_JAR:-$HOME/.cache/xiabao/android-all-14.jar}
if [ ! -f "$ANDROID_JAR" ]; then
  mkdir -p "$(dirname "$ANDROID_JAR")"
  curl -fsSL -o "$ANDROID_JAR" https://repo1.maven.org/maven2/org/robolectric/android-all/14-robolectric-10818077/android-all-14-robolectric-10818077.jar
fi
: "${XIABAO_KEYSTORE:?請設定 XIABAO_KEYSTORE（簽章金鑰 .p12 路徑）}"
: "${XIABAO_KEYPASS:?請設定 XIABAO_KEYPASS}"

rm -rf "$OUT"; mkdir -p "$OUT/gen" "$OUT/classes" "$DIST"
aapt package -f -m -J "$OUT/gen" -M AndroidManifest.xml -S res -I "$ANDROID_JAR" \
  --min-sdk-version 26 --target-sdk-version 34 -F "$OUT/unsigned.apk"
javac -nowarn -Xlint:-options -encoding UTF-8 --release 8 -classpath "$ANDROID_JAR" \
  -d "$OUT/classes" $(find src "$OUT/gen" -name '*.java')
dalvik-exchange --dex --min-sdk-version=26 --output="$OUT/classes.dex" "$OUT/classes"
(cd "$OUT" && zip -q -j unsigned.apk classes.dex)
zipalign -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
apksigner sign --ks "$XIABAO_KEYSTORE" --ks-pass env:XIABAO_KEYPASS --ks-key-alias xiabao \
  --out "$DIST/xiabao.apk" "$OUT/aligned.apk"
apksigner verify --print-certs "$DIST/xiabao.apk" | head -3
ls -la "$DIST/xiabao.apk"
