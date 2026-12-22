#!/usr/bin/env bash
# Metroviolencia (APK personal, com.mdk.metroviolencia) construïda a la Raspa (aapt + javac + d8 + zipalign + apksigner).
# Signa amb ~/.keys_metro/metroviu_sideload.jks (la mateixa clau que play/build_apk_linux.sh; NO va al repo) → les versions següents
# s'actualitzen damunt d'esta. Porta el token de data/token.txt: per això es publica en una carpeta de nom secret
# (web/descarregues/<secret>/, ~/.keys_metro/apk_dir.txt) amb un version.json que l'app consulta per avisar d'una versió nova.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; cd "$HERE"
TOOLS="${TOOLS:-$HOME/.tools_apk}"; ANDJAR="$TOOLS/android-34/android.jar"; R8="$TOOLS/r8.jar"
KS_DIR="$HOME/.keys_metro"; KS="$KS_DIR/metroviu_sideload.jks"; PASS="$(cat "$KS_DIR/pass.txt")"
[ -f "$KS_DIR/apk_dir.txt" ] || head -c 12 /dev/urandom | base64 | tr -d '/+=' | tr 'A-Z' 'a-z' > "$KS_DIR/apk_dir.txt"
SECRET="$(cat "$KS_DIR/apk_dir.txt")"
BASE_URL="https://metro.pr1.es/descarregues/$SECRET"
TOKEN="$(cat ../data/token.txt)"
VC="$(sed -n 's/.*android:versionCode="\([0-9]*\)".*/\1/p' AndroidManifest.xml | head -n1)"
VN="$(sed -n 's/.*android:versionName="\([^"]*\)".*/\1/p' AndroidManifest.xml | head -n1)"
BASE_LAN="${BASE_LAN:-http://192.168.1.100/metroviolencia/}"; BASE_EXT_HTTPS="${BASE_EXT_HTTPS:-https://metro.pr1.es/}"; BASE_EXT_HTTP="${BASE_EXT_HTTP:-http://home.pr1.es:5580/metroviolencia/}"
OUT=build; rm -rf "$OUT"; mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex" "$OUT/src/com/mdk/metroviolencia"
sed -e "s|__TOKEN__|${TOKEN}|g" -e "s|__BASE_LAN__|${BASE_LAN}|g" -e "s|__BASE_HTTPS__|${BASE_EXT_HTTPS}|g" -e "s|__BASE_HTTP__|${BASE_EXT_HTTP}|g" \
    -e "s|__UPDATE_URL__|${BASE_URL}/version.json|g" MainActivity.java.tmpl > "$OUT/src/com/mdk/metroviolencia/MainActivity.java"
aapt package -f -m -M AndroidManifest.xml -S res -I "$ANDJAR" -J "$OUT/gen" -F "$OUT/base.apk" --min-sdk-version 21 --target-sdk-version 34
javac -source 8 -target 8 -Xlint:-options -encoding UTF-8 -bootclasspath "$ANDJAR" -classpath "$ANDJAR" -d "$OUT/classes" \
  "$OUT/src/com/mdk/metroviolencia/MainActivity.java" "$OUT/gen/com/mdk/metroviolencia/R.java"
java -cp "$R8" com.android.tools.r8.D8 --release --min-api 21 --lib "$ANDJAR" --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
( cd "$OUT/dex" && aapt add -k ../base.apk classes.dex >/dev/null )
zipalign -f 4 "$OUT/base.apk" "$OUT/aligned.apk"
APK="Metroviolencia-$VN.apk"
apksigner sign --ks "$KS" --ks-pass "pass:$PASS" --key-pass "pass:$PASS" --out "$OUT/$APK" "$OUT/aligned.apk"
DEST="../web/descarregues/$SECRET"; mkdir -p "$DEST"; cp "$OUT/$APK" "$DEST/$APK"
printf '{"versionCode": %s, "versionName": "%s", "url": "%s/%s"}\n' "$VC" "$VN" "$BASE_URL" "$APK" > "$DEST/version.json"
echo "OK -> $BASE_URL/$APK  (versió $VN, code $VC)"
