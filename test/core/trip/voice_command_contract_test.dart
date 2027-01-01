import 'dart:io';

import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/net/recommend_response.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/trip/sync_api.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_ports.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:copilot/core/voice/voice_capability.dart';
import 'package:copilot/core/voice/zh_hk_templates.dart';
import 'package:flutter_test/flutter_test.dart';

Set<String> _extractKotlinCommandCodes(String source) {
  final enumMatch = RegExp(r'enum\s+class\s+CommandCode\s*\{([^}]*)\}', multiLine: true).firstMatch(source);
  if (enumMatch == null) {
    throw StateError('enum class CommandCode not found in CommandCodes.kt');
  }
  return enumMatch
      .group(1)!
      .split(',')
      .map((entry) => entry.replaceAll(RegExp(r'//.*'), '').trim())
      .where((entry) => entry.isNotEmpty)
      .toSet();
}

Set<String> _extractDartVoiceSwitchCases(String source) {
  final fnStart = source.indexOf('String onVoiceUtterance(');
  if (fnStart == -1) {
    throw StateError('onVoiceUtterance not found in trip_controller.dart');
  }
  final switchStart = source.indexOf('switch (code) {', fnStart);
  if (switchStart == -1) {
    throw StateError('switch (code) not found inside onVoiceUtterance');
  }
  final braceStart = source.indexOf('{', switchStart);
  var depth = 0;
  var switchEnd = -1;
  for (var i = braceStart; i < source.length; i++) {
    final ch = source[i];
    if (ch == '{') {
      depth += 1;
    } else if (ch == '}') {
      depth -= 1;
      if (depth == 0) {
        switchEnd = i;
        break;
      }
    }
  }
  if (switchEnd == -1) {
    throw StateError('Unclosed switch (code) block inside onVoiceUtterance');
  }
  final body = source.substring(braceStart + 1, switchEnd);
  return RegExp(r"case\s+'([A-Z0-9_]+)':")
      .allMatches(body)
      .map((m) => m.group(1)!)
      .toSet();
}

class _ContractPlatform implements TripPlatform {
  @override
  Future<bool> startForeground(StartupEntry entry) async => true;
  @override
  Future<void> stopForeground(String reason) async {}
  @override
  void applySamplingTier(SamplingTier tier) {}
  @override
  void setNotificationText(String text) {}
  @override
  void speak(String text, {String? utteranceId}) {}
  @override
  void interruptSpeech() {}
  @override
  void launchGateNavigation(String label, {double? lat, double? lng}) {}
  @override
  void startListening({bool hotword = false}) {}
  @override
  void stopListening() {}
}

class _ContractTransport implements ApiTransport {
  @override
  Future<HttpResult> post(String path, String bodyJson) async => const HttpResult(
        statusCode: 200,
        recommendResponse: RecommendResponse(
          status: 'SUCCESS',
          cards: [
            RecommendationCard(
              carparkId: 'CP_1',
              name: '甲場',
              type: 'INDOOR',
              vacancies: 5,
              distanceMeters: 120,
              feeSummary: '',
              spokenCue: '去甲場',
              isStale: false,
            ),
          ],
        ),
      );
}

class _ContractSync implements SyncApi {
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

void main() {
  test('Kotlin CommandCode enum matches Dart TripController onVoiceUtterance switch cases exactly', () {
    final kotlinSrc = File('android/app/src/main/kotlin/com/hkparking/copilot/voice/CommandCodes.kt').readAsStringSync();
    final dartSrc = File('lib/core/trip/trip_controller.dart').readAsStringSync();

    final kotlinEnums = _extractKotlinCommandCodes(kotlinSrc);
    final dartCases = _extractDartVoiceSwitchCases(dartSrc);

    final missingInDart = kotlinEnums.difference(dartCases);
    final extraInDart = dartCases.difference(kotlinEnums);
    expect(
      dartCases,
      equals(kotlinEnums),
      reason: 'CommandCode drift detected. missingInDart=$missingInDart, extraInDart=$extraInDart',
    );
  });

  test('Bridge forwards preferenceOverride from Kotlin DartBridgeRuntime to Dart TripController', () {
    final bridgeKt = File('android/app/src/main/kotlin/com/hkparking/copilot/bridge/DartBridgeRuntime.kt').readAsStringSync();
    final channelDart = File('lib/platform/trip_platform_channel.dart').readAsStringSync();

    expect(
      bridgeKt,
      contains('"preferenceOverride" to parsed.preferenceOverride.name'),
      reason: 'DartBridgeRuntime.emitUtterance must forward preferenceOverride',
    );
    expect(
      channelDart,
      contains("preferenceOverride: map['preferenceOverride'] as String?"),
      reason: 'ChannelTripPlatform must forward preferenceOverride to TripController.onVoiceUtterance',
    );
  });

  test('Every non-UNKNOWN Kotlin CommandCode executes in TripController without UNSUPPORTED or UNKNOWN', () async {
    final kotlinSrc = File('android/app/src/main/kotlin/com/hkparking/copilot/voice/CommandCodes.kt').readAsStringSync();
    final kotlinEnums = _extractKotlinCommandCodes(kotlinSrc);

    final store = TodayTripStore(MemoryPrefsPort(), hktDateOf: (_) => '2026-10-26', nowMs: () => 1000);
    final controller = TripController(
      platform: _ContractPlatform(),
      api: ApiClient(_ContractTransport(), sleeper: (_) async {}),
      store: store,
      sync: TodayTripSync(store, _ContractSync(), TripNetwork(true), nowMs: () => 1000),
      nowMs: () => 5000,
      delay: (_) async {},
      sessionIdFactory: () => 'sess_contract',
    );
    await controller.start(
      StartupEntry.a2,
      voice: const CapabilitySnapshot(
        stt: CapabilityStatus.available,
        tts: CapabilityStatus.available,
        mode: TripVoiceMode.fullVoice,
        voiceInputEnabled: true,
      ),
    );
    controller.lockDestinationAt('朗豪坊', 22.3193, 114.1694);
    controller.onFix(const LocFix(lat: 22.3193, lng: 114.1694, accuracyM: 10, speedKmh: 0, timestampMs: 1000));
    await controller.requestRecommendation();

    for (final code in kotlinEnums.where((c) => c != 'UNKNOWN')) {
      final result = controller.onVoiceUtterance(
        code: code,
        destinationName: code == 'SET_DESTINATION' ? '海港城' : null,
        preferenceOverride: code == 'METER_PREFERENCE_OVERRIDE' ? 'METERS_FOCUS' : null,
        confirmed: code == 'CONFIRM_TARGET',
      );
      expect(result, isNot('UNSUPPORTED'), reason: 'CommandCode.$code returned UNSUPPORTED');
      expect(result, isNot('UNKNOWN'), reason: 'CommandCode.$code fell through to UNKNOWN');
    }
  });
}
