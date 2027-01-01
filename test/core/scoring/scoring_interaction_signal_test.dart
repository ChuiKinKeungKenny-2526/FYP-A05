import 'dart:convert';

import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/net/recommend_response.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:copilot/core/scoring/scoring.dart';
import 'package:copilot/core/trip/api_client_sync_api.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_ports.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:flutter_test/flutter_test.dart';

class _StubPlatform implements TripPlatform {
  @override
  void applySamplingTier(SamplingTier tier) {}
  @override
  void interruptSpeech() {}
  @override
  void launchGateNavigation(String label, {double? lat, double? lng}) {}
  @override
  void setNotificationText(String text) {}
  @override
  void speak(String text, {String? utteranceId}) {}
  @override
  Future<bool> startForeground(StartupEntry entry) async => true;
  @override
  void startListening({bool hotword = false}) {}
  @override
  Future<void> stopForeground(String reason) async {}
  @override
  void stopListening() {}
}

class _DynamicTransport implements ApiTransport {
  _DynamicTransport(this.handler);

  final HttpResult Function(String path, String body) handler;
  final List<({String path, String body})> calls = [];

  @override
  Future<HttpResult> post(String path, String bodyJson) async {
    calls.add((path: path, body: bodyJson));
    return handler(path, bodyJson);
  }
}

RecommendResponse _twoCardResponse({String? configVersion, String? experimentArm}) {
  return RecommendResponse(
    status: 'SUCCESS',
    configVersion: configVersion,
    experimentArm: experimentArm,
    cards: const [
      RecommendationCard(
        carparkId: 'CP_A',
        name: 'A場',
        type: 'INDOOR',
        vacancies: 10,
        distanceMeters: 100,
        feeSummary: '\$20/hr',
        spokenCue: 'A場有位',
        isStale: false,
        availability: CardAvailability.available,
        commitAllowed: true,
      ),
      RecommendationCard(
        carparkId: 'CP_B',
        name: 'B場',
        type: 'INDOOR',
        vacancies: 8,
        distanceMeters: 250,
        feeSummary: '\$24/hr',
        spokenCue: 'B場有位',
        isStale: false,
        availability: CardAvailability.available,
        commitAllowed: true,
      ),
    ],
  );
}

TripController _buildController({
  required _DynamicTransport transport,
  required TodayTripStore store,
  ScoringConfigSyncService? syncService,
  void Function(ScoringInteractionSignal signal)? onSignal,
}) {
  final api = ApiClient(transport, sleeper: (_) async {});
  final sync = TodayTripSync(store, ApiClientSyncApi(api), TripNetwork(true));
  return TripController(
    platform: _StubPlatform(),
    api: api,
    store: store,
    sync: sync,
    nowMs: () => 1_700_000_000_000,
    delay: (_) async {},
    scoringConfigSync: syncService,
    onInteractionSignal: onSignal,
    sessionIdFactory: () => 'sess-signal-1',
  );
}

void main() {
  group('ScoringInteractionSignal model & buffer', () {
    test('serializes/deserializes cleanly and computes selectedTop1', () {
      final ts = DateTime.utc(2027, 1, 2, 1, 0, 0);
      final top1 = ScoringInteractionSignal(
        sessionId: 's1',
        configVersion: 'v4',
        experimentArm: 'canary',
        selectedRankIndex: 0,
        isRerouteOrAbandon: false,
        timestamp: ts,
        carparkId: 'CP_A',
        eventType: 'card_select',
      );
      expect(top1.selectedTop1, isTrue);

      final roundTrip = ScoringInteractionSignal.fromJson(top1.toJson());
      expect(roundTrip.sessionId, 's1');
      expect(roundTrip.configVersion, 'v4');
      expect(roundTrip.experimentArm, 'canary');
      expect(roundTrip.selectedRankIndex, 0);
      expect(roundTrip.isRerouteOrAbandon, isFalse);
      expect(roundTrip.timestamp, ts);
      expect(roundTrip.carparkId, 'CP_A');
      expect(roundTrip.eventType, 'card_select');
      expect(roundTrip.selectedTop1, isTrue);

      final rank2 = ScoringInteractionSignal(
        sessionId: 's1',
        configVersion: 'v4',
        experimentArm: 'canary',
        selectedRankIndex: 1,
        isRerouteOrAbandon: false,
        timestamp: ts,
      );
      expect(rank2.selectedTop1, isFalse);

      final reroute = ScoringInteractionSignal(
        sessionId: 's1',
        configVersion: 'v4',
        experimentArm: 'canary',
        selectedRankIndex: 0,
        isRerouteOrAbandon: true,
        timestamp: ts,
      );
      expect(reroute.selectedTop1, isFalse);
    });

    test('ScoringInteractionSignalBuffer caps entries as ring buffer', () {
      final buffer = ScoringInteractionSignalBuffer(maxEntries: 2);
      final ts = DateTime.utc(2027, 1, 2);
      for (var i = 0; i < 3; i++) {
        buffer.record(
          ScoringInteractionSignal(
            sessionId: 's$i',
            configVersion: 'v1',
            experimentArm: 'active',
            selectedRankIndex: i,
            isRerouteOrAbandon: false,
            timestamp: ts,
          ),
        );
      }
      expect(buffer.length, 2);
      expect(buffer.entries.map((e) => e.sessionId).toList(), ['s1', 's2']);
      buffer.clear();
      expect(buffer.length, 0);
    });
  });

  group('TripController version propagation & implicit signals', () {
    test('propagates config_version and experiment_arm from recommend response and retains prior values when omitted', () async {
      var recommendStep = 0;
      final transport = _DynamicTransport((path, body) {
        if (path == ApiClient.RECOMMEND) {
          recommendStep += 1;
          if (recommendStep == 1) {
            return HttpResult(
              statusCode: 200,
              recommendResponse: _twoCardResponse(
                configVersion: 'v11',
                experimentArm: 'canary',
              ),
            );
          }
          // Legacy response omitting config_version/experiment_arm
          return HttpResult(
            statusCode: 200,
            recommendResponse: _twoCardResponse(),
          );
        }
        return const HttpResult(statusCode: 200, bodyJson: '{"lock_revision":1}');
      });

      final store = TodayTripStore(MemoryPrefsPort(), nowMs: () => 1_700_000_000_000);
      final controller = _buildController(transport: transport, store: store);
      addTearDown(controller.dispose);

      await controller.start(StartupEntry.a2);
      controller.onFix(const LocFix(lat: 22.318, lng: 114.169, accuracyM: 5, speedKmh: 20, timestampMs: 1_700_000_000_000));
      controller.lockDestinationAt('朗豪坊', 22.318, 114.169, autoPrefetch: false);

      await controller.requestRecommendation();
      expect(controller.activeConfigVersion, 'v11');
      expect(controller.activeExperimentArm, 'canary');
      expect(controller.snapshot.configVersion, 'v11');
      expect(controller.snapshot.experimentArm, 'canary');

      // Second recommend omits version/arm -> retains prior effective values.
      await controller.requestRecommendation();
      expect(controller.activeConfigVersion, 'v11');
      expect(controller.activeExperimentArm, 'canary');

      // Crowd report carries active version/arm.
      await controller.submitCrowdReport('CP_A', 'BLOCKED');
      final crowdCall = transport.calls.last;
      expect(crowdCall.path, ApiClient.CROWD);
      final crowdBody = jsonDecode(crowdCall.body) as Map<String, Object?>;
      expect(crowdBody['config_version'], 'v11');
      expect(crowdBody['experiment_arm'], 'canary');
    });

    test('records top-1 select, non-top-1 switch, re-recommend, expand search, and abandon signals locally without extra HTTP calls', () async {
      final transport = _DynamicTransport((path, body) {
        if (path == ApiClient.RECOMMEND) {
          return HttpResult(
            statusCode: 200,
            recommendResponse: _twoCardResponse(
              configVersion: 'v6',
              experimentArm: 'active',
            ),
          );
        }
        return const HttpResult(statusCode: 200, bodyJson: '{"lock_revision":1}');
      });

      final emitted = <ScoringInteractionSignal>[];
      final store = TodayTripStore(MemoryPrefsPort(), nowMs: () => 1_700_000_000_000);
      final controller = _buildController(
        transport: transport,
        store: store,
        onSignal: emitted.add,
      );
      addTearDown(controller.dispose);

      await controller.start(StartupEntry.a2);
      controller.onFix(const LocFix(lat: 22.318, lng: 114.169, accuracyM: 5, speedKmh: 20, timestampMs: 1_700_000_000_000));
      controller.lockDestinationAt('朗豪坊', 22.318, 114.169, autoPrefetch: false);

      // 1) Initial recommend (no cards yet -> no reroute signal)
      await controller.requestRecommendation();
      expect(emitted, isEmpty);

      // 2) Select rank 0 card -> selectedTop1 == true
      await controller.confirmCandidate(0);
      expect(emitted.last.selectedRankIndex, 0);
      expect(emitted.last.selectedTop1, isTrue);
      expect(emitted.last.isRerouteOrAbandon, isFalse);
      expect(emitted.last.configVersion, 'v6');
      expect(emitted.last.experimentArm, 'active');

      // 3) Switch to rank 1 card -> isRerouteOrAbandon == true
      await controller.confirmCandidate(1);
      expect(emitted.last.selectedRankIndex, 1);
      expect(emitted.last.selectedTop1, isFalse);
      expect(emitted.last.isRerouteOrAbandon, isTrue);
      expect(emitted.last.eventType, 'card_switch');

      // 4) Re-recommend while cards exist -> isRerouteOrAbandon == true
      await controller.requestRecommendation();
      expect(emitted.last.selectedRankIndex, isNull);
      expect(emitted.last.isRerouteOrAbandon, isTrue);
      expect(emitted.last.eventType, 're_recommend');

      // 5) Expand search radius -> isRerouteOrAbandon == true
      await controller.expandSearchRadius();
      expect(emitted.last.selectedRankIndex, isNull);
      expect(emitted.last.isRerouteOrAbandon, isTrue);
      expect(emitted.last.eventType, 'expand_search');

      // 6) Abort trip without parking -> isRerouteOrAbandon == true
      final callsBeforeAbort = transport.calls.length;
      await controller.abortTripByUser(allowParkedCandidate: false);
      expect(emitted.last.selectedRankIndex, isNull);
      expect(emitted.last.isRerouteOrAbandon, isTrue);
      expect(emitted.last.eventType, 'trip_abandon');
      expect(controller.interactionSignals.length, emitted.length);

      // Verify only expected endpoints were called (no unimplemented telemetry endpoint).
      final paths = transport.calls.map((c) => c.path).toSet();
      expect(paths, everyElement(isIn({ApiClient.RECOMMEND, ApiClient.COMMIT, ApiClient.RELEASE})));
      expect(transport.calls.length, greaterThanOrEqualTo(callsBeforeAbort));
    });
  });
}
