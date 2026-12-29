# Local Wake-Word Setup (`"Hey Parking"`)

Step 3C standardizes the Android wake phrase on English **`"Hey Parking"`** (`NativeConfig.WAKE_PHRASE`) with a mutually-exclusive 3-way switcher in Settings:

| Mode | Wire Name | Default | Requirements |
|------|-----------|---------|--------------|
| **關閉／撳掣** (`OFF_TAP_TO_TALK`) | `off_tap` | Yes | None (zero background mic capture) |
| **Porcupine** (`PICOVOICE_PORCUPINE`) | `porcupine` | No | Local `PICOVOICE_ACCESS_KEY`, `hey_parking.ppn`, and Porcupine `.aar` |
| **Sherpa-ONNX** (`SHERPA_ONNX_KWS`) | `sherpa_onnx` | No | Local `sherpa-onnx` `.aar` and `.onnx` KWS model files |

> **Hard guardrail:** Never commit `.aar`, `.jar`, `.onnx`, `.ppn`, `.pv`, `android/local.properties`, or any Picovoice AccessKey. All paths below are explicitly listed in `.gitignore`.

## 1. Picovoice Porcupine (`PICOVOICE_PORCUPINE`)

1. Copy `android/local.properties.example` to `android/local.properties` (already gitignored) and set:
   ```properties
   PICOVOICE_ACCESS_KEY=<your-local-picovoice-access-key>
   ```
   `android/app/build.gradle.kts` exposes this as `BuildConfig.PICOVOICE_ACCESS_KEY`. Leaving it blank keeps Porcupine cleanly disabled.
2. Drop the Android Porcupine SDK `.aar` into:
   ```text
   android/app/libs/porcupine-android-<version>.aar
   ```
   `android/app/build.gradle.kts` automatically picks up local `.aar`/`.jar` files in `android/app/libs/` without failing when the directory is empty or missing.
3. Train or export the English `"Hey Parking"` keyword model and place it at:
   ```text
   android/app/src/main/assets/wakeword/hey_parking.ppn
   ```

If any of the AccessKey, `.ppn` asset, or `.aar` runtime class is missing, `PorcupineWakeWordEngine` reports a descriptive `unavailableReason` and `WakeWordEngineManager` degrades gracefully to `OFF_TAP_TO_TALK`.

## 2. Sherpa-ONNX KWS (`SHERPA_ONNX_KWS`)

1. Drop the Sherpa-ONNX Android `.aar` (~58 MB) into:
   ```text
   android/app/libs/sherpa-onnx-<version>.aar
   ```
2. Place an extracted KWS model folder (for example `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/` or `gigaspeech-3.3M/`) directly under `android/app/src/main/assets/wakeword/`:
   ```text
   android/app/src/main/assets/wakeword/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/
     ├── encoder-*.onnx
     ├── decoder-*.onnx
     ├── joiner-*.onnx
     ├── tokens.txt
     └── keywords.txt   (optional; configured with "Hey Parking")
   ```
   Files may also be placed directly inside `android/app/src/main/assets/wakeword/`.
3. Default tuning constants live in `android/app/src/main/kotlin/com/hkparking/copilot/NativeConfig.kt`:
   - `WAKE_SHERPA_DEFAULT_KEYWORDS_SCORE = 1.5f`
   - `WAKE_SHERPA_DEFAULT_KEYWORDS_THRESHOLD = 0.25f`
   - `WAKE_AUDIO_SAMPLE_RATE_HZ = 16000`

## 3. 0.2s Pre-STT Chime Sequencing & Telemetry

On wake-word detection (or optional tap-to-talk with chime):
1. Immediately pause/stop wake-word microphone capture.
2. Play a short ~180 ms notification chime (`WAKE_CHIME_DURATION_MS = 180L`).
3. Wait 200 ms (`CHIME_TO_STT_DELAY_MS = 200L`) so the chime tail clears completely.
4. Open Android `SpeechRecognizer` for Cantonese command capture.

Recent trigger events (capped at 20 items in memory, `WAKE_TELEMETRY_MAX_EVENTS = 20`) are visible and clearable inside **設定 → 喚醒詞引擎（"Hey Parking"） → 觸發延遲與分數記錄**.

## 4. Verifying Without Proprietary Binaries or Keys

All CI checks run cleanly with no `.aar`, `.onnx`, `.ppn`, or `PICOVOICE_ACCESS_KEY` present:

```powershell
Push-Location android; .\gradlew.bat :app:testDebugUnitTest --no-daemon; Pop-Location
flutter analyze
flutter test
```
