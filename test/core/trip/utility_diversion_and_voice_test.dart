import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:copilot/core/demo/utility_demo_scenarios.dart';
import 'package:copilot/core/nav/fake_nav_engine.dart';
import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/trip/diversion_models.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/trip/sync_api.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_ports.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:copilot/core/utility/utility_dataset_store.dart';
import 'package:copilot/core/voice/voice_capability.dart';
import 'package:copilot/core/voice/zh_hk_templates.dart';
import 'package:flutter_test/flutter_test.dart';

const _fullVoice = CapabilitySnapshot(
  stt: CapabilityStatus.available,
  tts: CapabilityStatus.available,
  mode: TripVoiceMode.fullVoice,
  voiceInputEnabled: true,
);

class _FakePlatform implements TripPlatform {
  final spoken = <String>[];
  int interrupts = 0;

  @override
  Future<bool> startForeground(StartupEntry entry) async => true;
  @override
  Future<void> stopForeground(String reason) async {}
  @override
  void applySamplingTier(SamplingTier tier) {}
  @override
  void setNotificationText(String text) {}
  @override
  void speak(String text, {String? utteranceId}) => spoken.add(text);
  @override
  void interruptSpeech() => interrupts += 1;
  @override
  void launchGateNavigation(String label, {double? lat, double? lng}) {}
  @override
  void startListening({bool hotword = false}) {}
  @override
  void stopListening() {}
}

class _NoSync implements SyncApi {
  @override
  Future<CallOutcome> syncDriverConfirmed(String sessionId, int timestampSec, {ParkedEventIdentity identity = ParkedEventIdentity.legacy}) async =>
      const CallOutcome(succeeded: false, httpStatus: 500, spokenCues: [], attempts: 1, waitIntervalsMs: [], shouldTurnGrey: false, shouldTurnReady: false);
  @override
  Future<CallOutcome> submitTripReport({
    required String sessionId,
    required String carparkId,
    required String ratingTag,
    required String perkStatusTag,
    required String perkNotes,
    required int tripTimestampSec,
    List<String> issueTags = const [],
    String? configVersion,
    String? experimentArm,
  }) async =>
      const CallOutcome(succeeded: false, httpStatus: 500, spokenCues: [], attempts: 1, waitIntervalsMs: [], shouldTurnGrey: false, shouldTurnReady: false);
  @override
  Future<CallOutcome> submitDemoReport({
    required String sessionId,
    required String carparkId,
    required String scenarioId,
    required String ratingTag,
    required String perkStatusTag,
    required String perkNotes,
    required int tripTimestampSec,
    List<String> issueTags = const [],
  }) async =>
      const CallOutcome(succeeded: false, httpStatus: 500, spokenCues: [], attempts: 1, waitIntervalsMs: [], shouldTurnGrey: false, shouldTurnReady: false);
}

class _RecordingTransport implements ApiTransport {
  final calls = <(String path, String body)>[];
  HttpResult Function(String path, String body)? handler;

  @override
  Future<HttpResult> post(String path, String bodyJson) async {
    if (path == ApiClient.RECOMMEND && handler == null) {
      return const HttpResult(statusCode: 200, bodyJson: '{"status":"SUCCESS","cards":[]}');
    }
    calls.add((path, bodyJson));
    return handler?.call(path, bodyJson) ??
        const HttpResult(statusCode: 0, timedOut: true);
  }
}

class _DelayController {
  final pending = <(int ms, Completer<void> completer)>[];

  Future<void> call(int ms) {
    final c = Completer<void>();
    pending.add((ms, c));
    return c.future;
  }

  void completeFirst() => pending.removeAt(0).$2.complete();
}

Future<(TripController, _RecordingTransport, _FakePlatform, _DelayController, TripNetwork)> _makeController({
  bool online = true,
  bool cloudOnlyVoiceTest = false,
}) async {
  final transport = _RecordingTransport();
  final platform = _FakePlatform();
  final delay = _DelayController();
  final network = TripNetwork(online);
  final store = TodayTripStore(MemoryPrefsPort(), hktDateOf: (_) => '2026-12-29', nowMs: () => 1000);
  final utilityStore = UtilityDatasetStore(loadAsset: (p) => File(p).readAsString());
  final controller = TripController(
    platform: platform,
    api: ApiClient(transport, sleeper: (_) async {}),
    store: store,
    sync: TodayTripSync(store, _NoSync(), network, nowMs: () => 1000),
    nowMs: () => 5000,
    delay: delay.call,
    network: network,
    navEngine: FakeNavEngine(),
    utilityStore: utilityStore,
    cloudOnlyVoiceTest: cloudOnlyVoiceTest,
    sessionIdFactory: () => 'sess_u1',
  );
  await controller.start(StartupEntry.a2, voice: _fullVoice);
  controller.lockDestinationAt('朗豪坊', 22.3180, 114.1686, autoPrefetch: false);
  controller.onFix(const LocFix(lat: 22.32343, lng: 114.16218, accuracyM: 10, speedKmh: 20, timestampMs: 5000));
  transport.calls.clear();
  return (controller, transport, platform, delay, network);
}

void main() {
  test('Layer 0 CANCEL and MUTE/UNMUTE always intercept locally even in cloudOnlyVoiceTest mode', () async {
    final (controller, transport, platform, _, _) = await _makeController(cloudOnlyVoiceTest: true);
    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_TOILET',
        targetName: '洋松街公廁',
        targetLat: 22.32343,
        targetLng: 114.16218,
        distanceM: 30,
        spokenCue: '轉去？',
        createdAtMs: 5000,
      ),
      speakCue: false,
    );

    final muteRes = await controller.handleVoiceTranscript('導航靜音');
    expect(muteRes.handledCode, 'MUTE_NAV');
    expect(muteRes.sourceLayer, 'layer0_local');
    expect(controller.snapshot.navMuted, isTrue);

    final unmuteRes = await controller.handleVoiceTranscript('開返導航聲');
    expect(unmuteRes.handledCode, 'UNMUTE_NAV');
    expect(controller.snapshot.navMuted, isFalse);

    final cancelRes = await controller.handleVoiceTranscript('算啦，取消');
    expect(cancelRes.handledCode, 'CANCEL');
    expect(cancelRes.sourceLayer, 'layer0_local');
    expect(controller.snapshot.pendingDiversion, isNull);
    expect(platform.interrupts, greaterThanOrEqualTo(1));

    expect(transport.calls, isEmpty, reason: 'Layer 0 must NEVER hit cloud even when cloudOnlyVoiceTest is true');
  });

  test('cloudOnlyVoiceTest bypasses local non-cancel rules and posts directly to /v1/voice/intent', () async {
    final (controller, transport, _, _, _) = await _makeController(cloudOnlyVoiceTest: true);
    transport.handler = (path, body) {
      if (path == ApiClient.VOICE_INTENT) {
        return HttpResult(
          statusCode: 200,
          bodyJson: jsonEncode({
            'intent': 'FIND_TOILET',
            'action_mode': 'DIVERSION_CONFIRM',
            'needs_confirm': true,
            'confirm_ttl_seconds': 15,
            'spoken_cue': '雲端：最近係洋松街公廁，幫你轉去好唔好？',
            'candidate': {
              'kind': 'toilet',
              'id': 'fehd:53',
              'name': '洋松街公廁',
              'address': '洋松街105號',
              'lat': 22.32343,
              'lng': 114.16218,
              'distance_m': 12,
            },
            'source_layer': 'gemini_flash_lite',
          }),
        );
      }
      return const HttpResult(statusCode: 404);
    };

    // Even a normally-local phrase ("搵停車場") routes straight to cloud in cloud-only test mode.
    final res = await controller.handleVoiceTranscript('搵停車場', preParsedCode: 'FIND_PARKING');
    expect(res.usedCloud, isTrue);
    expect(transport.calls.single.$1, ApiClient.VOICE_INTENT);
    expect(controller.snapshot.pendingDiversion!.targetName, '洋松街公廁');
  });

  test('offline Boundary A and cloud timeout Boundary B fall back to local UtilityDatasetStore without grey lamp', () async {
    final (offlineCtrl, offlineTransport, _, _, _) = await _makeController(online: false);
    final offRes = await offlineCtrl.handleVoiceTranscript('唔好意思，急搵公廁');
    expect(offRes.usedOfflineFallback, isTrue);
    expect(offRes.sourceLayer, 'offline_utility');
    expect(offlineTransport.calls, isEmpty);
    expect(offlineCtrl.snapshot.pendingDiversion, isNotNull);
    expect(offlineCtrl.snapshot.pendingDiversion!.candidate!.hasPairedPetrol, isTrue);
    expect(offlineCtrl.capsuleLight, isNot(CapsuleLight.greyBreathing));

    final (flakyCtrl, flakyTransport, _, _, _) = await _makeController(online: true);
    flakyTransport.handler = (_, _) => const HttpResult(statusCode: 0, timedOut: true);
    final fbRes = await flakyCtrl.handleVoiceTranscript('急症室喺邊');
    expect(fbRes.usedCloud, isTrue);
    expect(fbRes.usedOfflineFallback, isTrue);
    expect(flakyCtrl.snapshot.pendingDiversion, isNotNull);
    expect(flakyCtrl.snapshot.pendingDiversion!.spokenCue, contains('急症室輪候時間暫時未更新'));
    expect(flakyCtrl.capsuleLight, isNot(CapsuleLight.greyBreathing));
  });

  test('PENDING_CONFIRM clamps TTL to 10-15s and auto-expires without changing route', () async {
    final (controller, _, _, delay, _) = await _makeController();
    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_PETROL',
        targetName: '某油站',
        targetLat: 22.320,
        targetLng: 114.166,
        distanceM: 200,
        spokenCue: '轉去某油站？',
        createdAtMs: 5000,
        ttlSeconds: 99, // clamped to 15s
      ),
    );
    expect(delay.pending.single.$1, 15000);
    expect(controller.snapshot.pendingDiversion, isNotNull);
    expect(controller.tsm.destinationName, '朗豪坊');

    delay.completeFirst();
    await Future<void>.delayed(Duration.zero);
    expect(controller.snapshot.pendingDiversion, isNull);
    expect(controller.tsm.destinationName, '朗豪坊');
    expect(controller.confirmNote, contains('逾時'));

    // Also clamp below 10s up to 10s.
    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_AED',
        targetName: '某 AED',
        targetLat: 22.320,
        targetLng: 114.166,
        distanceM: 80,
        spokenCue: '轉去？',
        createdAtMs: 5000,
        ttlSeconds: 2,
      ),
      speakCue: false,
    );
    expect(delay.pending.single.$1, 10000);
  });

  test('1-slot previousTripContext saves, overwrites older slot, restores by voice, and clears on trip end', () async {
    final (controller, _, _, _, _) = await _makeController();

    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_TOILET',
        targetName: '洋松街公廁',
        targetLat: 22.32343,
        targetLng: 114.16218,
        distanceM: 30,
        spokenCue: '轉去洋松街公廁？',
        createdAtMs: 5000,
      ),
      speakCue: false,
    );
    await controller.confirmPendingDiversion();
    expect(controller.tsm.destinationName, '洋松街公廁');
    expect(controller.snapshot.previousTripContext!.destinationName, '朗豪坊');

    // Second diversion overwrites older 1-slot value (never stacks).
    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_PETROL',
        targetName: '油站乙',
        targetLat: 22.320,
        targetLng: 114.166,
        distanceM: 120,
        spokenCue: '轉去油站乙？',
        createdAtMs: 6000,
      ),
      speakCue: false,
    );
    await controller.confirmPendingDiversion();
    expect(controller.tsm.destinationName, '油站乙');
    expect(controller.snapshot.previousTripContext!.destinationName, '洋松街公廁');

    // Restore via Cantonese voice command clears the slot.
    final restoreRes = await controller.handleVoiceTranscript('繼續去原本嗰度');
    expect(restoreRes.handledCode, 'RESTORE_PREVIOUS_TRIP');
    expect(controller.tsm.destinationName, '洋松街公廁');
    expect(controller.snapshot.previousTripContext, isNull);

    // Ending trip clears any saved previousTripContext.
    controller.armPendingDiversion(
      const PendingDiversion(
        intent: 'FIND_AED',
        targetName: 'AED 丙',
        targetLat: 22.321,
        targetLng: 114.165,
        distanceM: 90,
        spokenCue: '轉去 AED 丙？',
        createdAtMs: 7000,
      ),
      speakCue: false,
    );
    await controller.confirmPendingDiversion();
    expect(controller.snapshot.previousTripContext, isNotNull);
    await controller.abortTripByUser(allowParkedCandidate: false);
    expect(controller.snapshot.previousTripContext, isNull);
    expect(controller.snapshot.pendingDiversion, isNull);
  });

  test('all 5 UtilityDemoRunner scenarios execute deterministically', () async {
    final store = UtilityDatasetStore(loadAsset: (p) => File(p).readAsString());
    final runner = UtilityDemoRunner(store, nowMs: () => 9000);

    final s1 = await runner.run(UtilityDemoScenarioId.toiletDiversionRestore);
    expect(s1.primaryDiversion!.candidate!.hasPairedPetrol, isTrue);
    expect(s1.priorDestinationName, '朗豪坊');

    final s2 = await runner.run(UtilityDemoScenarioId.petrolAndEv);
    expect(s2.primaryDiversion, isNotNull);
    expect(s2.secondaryCandidate, isNotNull);

    final s3 = await runner.run(UtilityDemoScenarioId.emergencyAed);
    expect(s3.primaryDiversion!.candidate!.streetLevel, isTrue);

    final s4 = await runner.run(UtilityDemoScenarioId.nearestAeHospital);
    expect(s4.spokenCue, contains('非緊急輪候'));
    expect(s4.degradedSpokenCue, contains('急症室輪候時間暫時未更新'));

    final s5 = await runner.run(UtilityDemoScenarioId.offlineBoundaryA);
    expect(s5.offlineMode, isTrue);
    expect(s5.primaryDiversion, isNotNull);
    expect(s5.secondaryCandidate!.buildSpokenCue(), contains('急症室輪候時間暫時未更新'));
  });
}
