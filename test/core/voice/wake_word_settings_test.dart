import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/voice/wake_word_models.dart';
import 'package:copilot/platform/trip_platform_channel.dart';
import 'package:copilot/v2/settings_page.dart';
import 'package:copilot/v2/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  final calls = <MethodCall>[];

  setUp(() {
    calls.clear();
    OverlayChannel.resetForTest();
    OverlayChannel.attach();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(OverlayChannel.channel, (call) async {
      calls.add(call);
      return null;
    });
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(OverlayChannel.channel, null);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    OverlayChannel.resetForTest();
  });

  test('WakeWordEngineMode parses wire values and defaults to offTapToTalk', () {
    expect(WakeWordEngineMode.defaultMode, WakeWordEngineMode.offTapToTalk);
    expect(WakeWordEngineMode.fromWire(null), WakeWordEngineMode.offTapToTalk);
    expect(WakeWordEngineMode.fromWire(''), WakeWordEngineMode.offTapToTalk);
    expect(WakeWordEngineMode.fromWire('unknown'), WakeWordEngineMode.offTapToTalk);
    expect(WakeWordEngineMode.fromWire('off_tap'), WakeWordEngineMode.offTapToTalk);
    expect(WakeWordEngineMode.fromWire('porcupine'), WakeWordEngineMode.picovoicePorcupine);
    expect(WakeWordEngineMode.fromWire('SHERPA_ONNX'), WakeWordEngineMode.sherpaOnnxKws);
    expect(WakeWordEngineMode.fromWire('sherpaOnnxKws'), WakeWordEngineMode.sherpaOnnxKws);
  });

  test('PreferenceManager 3-way wake-word mode preserves hotwordEnabled compatibility', () async {
    final manager = PreferenceManager();
    expect(manager.wakeWordMode, WakeWordEngineMode.offTapToTalk);
    expect(manager.hotwordEnabled, isTrue);

    await manager.setWakeWordMode(WakeWordEngineMode.picovoicePorcupine);
    expect(manager.wakeWordMode, WakeWordEngineMode.picovoicePorcupine);
    expect(manager.hotwordEnabled, isTrue);
    expect(calls.last.method, 'setPreferences');
    expect(calls.last.arguments, {
      'preference': 'SMART_HYBRID',
      'hotwordEnabled': true,
      'wakeWordMode': 'porcupine',
    });

    await manager.setHotwordEnabled(false);
    expect(manager.hotwordEnabled, isFalse);
    expect(manager.wakeWordMode, WakeWordEngineMode.offTapToTalk);
    expect(calls.last.arguments, {
      'preference': 'SMART_HYBRID',
      'hotwordEnabled': false,
    });

    await manager.setWakeWordMode(WakeWordEngineMode.sherpaOnnxKws);
    expect(manager.hotwordEnabled, isTrue);
    expect(manager.wakeWordMode, WakeWordEngineMode.sherpaOnnxKws);
    expect(calls.last.arguments, {
      'preference': 'SMART_HYBRID',
      'hotwordEnabled': true,
      'wakeWordMode': 'sherpa_onnx',
    });
  });

  testWidgets('SettingsPage renders 3-way wake-word selector, readiness badges, and telemetry log with clear button',
      (tester) async {
    final tripCalls = <MethodCall>[];
    final storedPrefs = <String, String?>{
      TripRuntime.wakeWordModePrefKey: 'off_tap',
      TripRuntime.hotwordPrefKey: 'true',
    };
    var telemetryItems = <Map<String, Object?>>[
      {
        'mode': 'sherpa_onnx',
        'keyword': 'Hey Parking',
        'detectLatencyMs': 36,
        'chimeToSttMs': 200,
        'score': 0.91,
        'outcome': 'chime_to_stt_started',
        'timestampMs': 1700000000000,
        'detail': null,
      },
    ];
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async {
      tripCalls.add(call);
      switch (call.method) {
        case 'prefsLoad':
          return storedPrefs;
        case 'prefsPut':
          final args = Map<String, Object?>.from(call.arguments as Map);
          storedPrefs[args['key'] as String] = args['value'] as String?;
          return null;
        case 'getWakeWordStatus':
          return {
            'activeMode': 'off_tap',
            'configuredMode': storedPrefs[TripRuntime.wakeWordModePrefKey] ?? 'off_tap',
            'wakePhrase': 'Hey Parking',
            'porcupineReady': false,
            'sherpaReady': true,
            'unavailableReasons': {
              'porcupine': 'MISSING_ACCESS_KEY: 未設定 PICOVOICE_ACCESS_KEY',
            },
            'engineRunning': false,
            'pausedByStt': false,
            'pausedByTts': false,
          };
        case 'setWakeWordMode':
          final mode = (call.arguments as Map)['mode'] as String;
          storedPrefs[TripRuntime.wakeWordModePrefKey] = mode;
          return {
            'activeMode': mode == 'porcupine' ? 'off_tap' : mode,
            'configuredMode': mode,
            'wakePhrase': 'Hey Parking',
            'porcupineReady': false,
            'sherpaReady': true,
            'unavailableReasons': {
              'porcupine': 'MISSING_ACCESS_KEY: 未設定 PICOVOICE_ACCESS_KEY',
            },
            'engineRunning': false,
            'pausedByStt': false,
            'pausedByTts': false,
          };
        case 'getWakeWordTelemetry':
          return telemetryItems;
        case 'clearWakeWordTelemetry':
          telemetryItems = [];
          return null;
      }
      return null;
    });

    await tester.runAsync(() => TripRuntime.instance.attach());
    await tester.runAsync(() => TripRuntime.instance.setWakeWordMode(WakeWordEngineMode.offTapToTalk));
    TripRuntime.instance.wakeWordTelemetryNotifier.value =
        telemetryItems.map((e) => WakeWordTelemetryEntry.fromMap(e)).toList();

    await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const SettingsPage()));
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(find.byKey(const Key('wakeword_settings_panel')), 300);
    expect(find.byKey(const Key('wakeword_mode_selector')), findsOneWidget);
    expect(find.text('關閉／撳掣'), findsOneWidget);
    expect(find.text('Porcupine'), findsOneWidget);
    expect(find.text('Sherpa-ONNX'), findsOneWidget);
    expect(find.text('Porcupine: 未就緒'), findsOneWidget);
    expect(find.text('Sherpa-ONNX: 就緒'), findsOneWidget);

    // Selecting unavailable Porcupine shows fallback reason cleanly.
    await tester.ensureVisible(find.byKey(const Key('wakeword_mode_porcupine')));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('wakeword_mode_porcupine')));
      await Future<void>.delayed(const Duration(milliseconds: 30));
    });
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('wakeword_unavailable_note')), findsOneWidget);
    expect(find.textContaining('MISSING_ACCESS_KEY'), findsWidgets);

    // Expand telemetry panel and verify latency/score entry + clear button.
    await tester.scrollUntilVisible(find.byKey(const Key('wakeword_telemetry_panel')), 200);
    await tester.ensureVisible(find.text('觸發延遲與分數記錄（1）'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('觸發延遲與分數記錄（1）'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const Key('wakeword_telemetry_item_0')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('wakeword_telemetry_item_0')), findsOneWidget);
    expect(find.textContaining('偵測 36ms'), findsOneWidget);
    expect(find.textContaining('響鈴→STT 200ms'), findsOneWidget);
    expect(find.textContaining('分數 0.91'), findsOneWidget);

    await tester.ensureVisible(find.byKey(const Key('wakeword_telemetry_clear_btn')));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('wakeword_telemetry_clear_btn')));
      await Future<void>.delayed(const Duration(milliseconds: 30));
    });
    await tester.pumpAndSettle();
    expect(find.text('暫時未有喚醒詞觸發記錄'), findsOneWidget);
    expect(tripCalls.any((c) => c.method == 'clearWakeWordTelemetry'), isTrue);

    // Restore default mode cleanly.
    await tester.runAsync(() => TripRuntime.instance.setWakeWordMode(WakeWordEngineMode.offTapToTalk));
  });
}
