#!/usr/bin/env bash
# MetroViu · APK instal·lable (sideload) construïda a la Raspa (Linux aarch64), sense Gradle ni aapt2:
# aapt (Debian) + javac + d8 (r8.jar) + zipalign + apksigner. El mateix codi que l'AAB de Google Play (play/MainActivity.java).
#
# Cal: sudo apt install aapt apksigner zipalign ; ~/.tools_apk/android-34/android.jar i ~/.tools_apk/r8.jar
#   (platform-34-ext7_r02.zip de dl.google.com i r8-8.5.35.jar de maven.google.com).
# Clau de signatura: ~/.keys_metro/metroviu_sideload.jks (es crea sola; NO va al repo). Si ja hi ha una MetroViu instal·lada signada
# amb una altra clau (p. ex. la de Pecera), Android no deixa actualitzar-la: cal desinstal·lar-la abans.
# Ús: play/build_apk_linux.sh  → play/build/MetroViu-<versió>.apk
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
TOOLS="${TOOLS:-$HOME/.tools_apk}"
ANDJAR="$TOOLS/android-34/android.jar"
R8="$TOOLS/r8.jar"
KS_DIR="$HOME/.keys_metro"; KS="$KS_DIR/metroviu_sideload.jks"; KS_PASS_FILE="$KS_DIR/pass.txt"
mkdir -p "$KS_DIR"; chmod 700 "$KS_DIR"
if [ ! -f "$KS" ]; then
  head -c 18 /dev/urandom | base64 | tr -d '/+=' > "$KS_PASS_FILE"; chmod 600 "$KS_PASS_FILE"
  keytool -genkeypair -keystore "$KS" -alias metroviu -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass "$(cat "$KS_PASS_FILE")" -keypass "$(cat "$KS_PASS_FILE")" -dname "CN=MetroViu, O=MDK" >/dev/null
  chmod 600 "$KS"
fi
PASS="$(cat "$KS_PASS_FILE")"
VNAME="$(sed -n 's/.*android:versionName="\([^"]*\)".*/\1/p' AndroidManifest.xml | head -n1)"
OUT=build; rm -rf "$OUT"; mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex"

echo "[1/6] aapt (manifest + recursos)"
aapt package -f -m -M AndroidManifest.xml -S res -I "$ANDJAR" -J "$OUT/gen" -F "$OUT/base.apk" --min-sdk-version 24 --target-sdk-version 34
echo "[2/6] javac"
javac -source 8 -target 8 -Xlint:-options -encoding UTF-8 -bootclasspath "$ANDJAR" -classpath "$ANDJAR" -d "$OUT/classes" \
  MainActivity.java "$OUT/gen/es/metroviu/app/R.java"
echo "[3/6] d8"
java -cp "$R8" com.android.tools.r8.D8 --release --min-api 24 --lib "$ANDJAR" --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
echo "[4/6] classes.dex dins l'APK"
( cd "$OUT/dex" && aapt add -k ../base.apk classes.dex >/dev/null )
echo "[5/6] zipalign"
zipalign -f 4 "$OUT/base.apk" "$OUT/aligned.apk"
echo "[6/6] apksigner"
apksigner sign --ks "$KS" --ks-pass "pass:$PASS" --key-pass "pass:$PASS" --out "$OUT/MetroViu-$VNAME.apk" "$OUT/aligned.apk"
apksigner verify --print-certs "$OUT/MetroViu-$VNAME.apk" | head -n 2
echo "OK -> $HERE/$OUT/MetroViu-$VNAME.apk"
