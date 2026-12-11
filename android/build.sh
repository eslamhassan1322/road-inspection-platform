#!/bin/bash
# Build the Road Inspection Android APK without Android Studio and without Gradle.
#
# What it needs, and nothing else:
#   - Android SDK build-tools (aapt2, d8, zipalign, apksigner)
#   - one platform jar (android.jar)
#   - a JDK 17 (javac, keytool)
#
# Point it at them with environment variables if they are not in the usual places:
#   ANDROID_SDK        e.g. ~/Android/Sdk        (build-tools/* and platforms/* are found inside it)
#   BUILD_TOOLS        e.g. ~/Android/Sdk/build-tools/34.0.0
#   ANDROID_JAR        e.g. ~/Android/Sdk/platforms/android-34/android.jar
#   JAVA_HOME          e.g. /usr/lib/jvm/temurin-17
#   KEYSTORE           path to a signing keystore (created on first run if missing)
#
# The TensorFlow Lite Java bindings are downloaded from Maven Central on first run;
# they are not vendored into this repository.
set -e

APP="$(cd "$(dirname "$0")" && pwd)"
OUT="$APP/build"
DEPS="$OUT/deps"
TFLITE_VERSION=2.16.1

if [ -z "$BUILD_TOOLS" ]; then
  SDK_GUESS="${ANDROID_SDK:-${ANDROID_HOME:-$HOME/Android/Sdk}}"
  BUILD_TOOLS=$(ls -d "$SDK_GUESS"/build-tools/* 2>/dev/null | sort -V | tail -1)
fi
if [ -z "$ANDROID_JAR" ]; then
  SDK_GUESS="${ANDROID_SDK:-${ANDROID_HOME:-$HOME/Android/Sdk}}"
  ANDROID_JAR=$(ls "$SDK_GUESS"/platforms/*/android.jar 2>/dev/null | sort -V | tail -1)
fi
if [ -z "$JAVA_HOME" ]; then
  JAVAC=javac
  KEYTOOL=keytool
else
  JAVAC="$JAVA_HOME/bin/javac"
  KEYTOOL="$JAVA_HOME/bin/keytool"
fi
KEYSTORE="${KEYSTORE:-$APP/keystore/release.keystore}"

for tool in "$BUILD_TOOLS/aapt2" "$BUILD_TOOLS/d8" "$BUILD_TOOLS/zipalign" "$BUILD_TOOLS/apksigner"; do
  [ -x "$tool" ] || { echo "missing build tool: $tool (set BUILD_TOOLS)" >&2; exit 1; }
done
[ -f "$ANDROID_JAR" ] || { echo "missing android.jar (set ANDROID_JAR)" >&2; exit 1; }
[ -f "$APP/assets/road_damage.tflite" ] || {
  echo "assets/road_damage.tflite is missing. Run export_from_pt.py on a trained checkpoint first." >&2
  exit 1
}

rm -rf "$OUT/gen" "$OUT/classes" "$OUT/dex"
mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex" "$DEPS"

# TensorFlow Lite Java bindings: the runtime AAR and the API AAR.
if [ ! -f "$DEPS/tensorflow-lite.jar" ]; then
  echo "downloading TensorFlow Lite $TFLITE_VERSION from Maven Central..."
  curl -sSL -o "$DEPS/tensorflow-lite.aar" \
    "https://repo1.maven.org/maven2/org/tensorflow/tensorflow-lite/$TFLITE_VERSION/tensorflow-lite-$TFLITE_VERSION.aar"
  curl -sSL -o "$DEPS/tensorflow-lite-api.aar" \
    "https://repo1.maven.org/maven2/org/tensorflow/tensorflow-lite-api/$TFLITE_VERSION/tensorflow-lite-api-$TFLITE_VERSION.aar"
  (cd "$DEPS" && mkdir -p rt api && unzip -q -o tensorflow-lite.aar -d rt && unzip -q -o tensorflow-lite-api.aar -d api)
fi

"$BUILD_TOOLS/aapt2" compile --dir "$APP/res" -o "$OUT/res.zip"
"$BUILD_TOOLS/aapt2" link -o "$OUT/base.apk" -I "$ANDROID_JAR" \
  --manifest "$APP/AndroidManifest.xml" \
  "$OUT/res.zip" -A "$APP/assets" \
  --java "$OUT/gen" \
  --min-sdk-version 24 --target-sdk-version 34

"$JAVAC" -nowarn -encoding UTF-8 -source 8 -target 8 -bootclasspath "$ANDROID_JAR" \
  -classpath "$DEPS/rt/classes.jar:$DEPS/api/classes.jar" \
  -d "$OUT/classes" \
  $(find "$OUT/gen" -name '*.java') \
  $(find "$APP/src" -name '*.java') > "$OUT/javac.log" 2>&1 || true
if grep -q "error:" "$OUT/javac.log"; then cat "$OUT/javac.log"; exit 1; fi

find "$OUT/classes" -name '*.class' > "$OUT/classes.txt"
"$BUILD_TOOLS/d8" --lib "$ANDROID_JAR" --min-api 24 --output "$OUT/dex" \
  @"$OUT/classes.txt" "$DEPS/rt/classes.jar" "$DEPS/api/classes.jar"

(cd "$OUT/dex" && zip -q "$OUT/base.apk" classes.dex)
mkdir -p "$OUT/lib/arm64-v8a" "$OUT/lib/armeabi-v7a"
cp "$DEPS/rt/jni/arm64-v8a/libtensorflowlite_jni.so" "$OUT/lib/arm64-v8a/"
cp "$DEPS/rt/jni/armeabi-v7a/libtensorflowlite_jni.so" "$OUT/lib/armeabi-v7a/"
(cd "$OUT" && zip -q -r base.apk lib)

"$BUILD_TOOLS/zipalign" -f 4 "$OUT/base.apk" "$OUT/aligned.apk"

if [ ! -f "$KEYSTORE" ]; then
  echo "no keystore at $KEYSTORE - creating one (sideload-only signing key)"
  mkdir -p "$(dirname "$KEYSTORE")"
  "$KEYTOOL" -genkeypair -keystore "$KEYSTORE" -storepass roadinspect -keypass roadinspect \
    -alias roadinspection -keyalg RSA -keysize 2048 -validity 10950 \
    -dname "CN=Road Inspection, O=Road Inspection, C=EG" >/dev/null 2>&1
fi

"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:roadinspect --key-pass pass:roadinspect \
  --out "$APP/RoadInspectionOffline.apk" "$OUT/aligned.apk"
"$BUILD_TOOLS/apksigner" verify "$APP/RoadInspectionOffline.apk"
echo "built: $APP/RoadInspectionOffline.apk"
