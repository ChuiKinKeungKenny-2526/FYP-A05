import 'dart:async';
import 'dart:convert';

import 'package:copilot/app/app_mode.dart';
import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_config.dart';
import 'package:copilot/core/demo/demo_scenario_service.dart';
import 'package:copilot/core/nav/fake_nav_engine.dart';
import 'package:copilot/core/nav/nav_engine.dart';
import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/net/recommend_response.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/trip/diversion_models.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/trip/sync_api.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_ports.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:copilot/core/voice/voice_capability.dart';
import 'package:copilot/core/voice/zh_hk_templates.dart';
import 'package:copilot/platform/trip_platform_channel.dart';
import 'package:copilot/v2/cockpit_screen.dart';
import 'package:copilot/main.dart';
import 'package:copilot/v2/parking_deck.dart';
import 'package:copilot/v2/preferences_page.dart';
import 'package:copilot/v2/settings_page.dart';
import 'package:copilot/v2/theme.dart';
import 'package:copilot/v2/theme_controller.dart';
import 'package:copilot/v2/trip_cockpit.dart';
import 'package:copilot/v2/trips_page.dart';
import 'package:copilot/v2/tutorial_page.dart';
import 'package:copilot/v2/widgets.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

RecommendationCard _card({String id = 'CP', String name = '朗豪坊', bool demo = false, bool commitAllowed = true}) => RecommendationCard(
      carparkId: id,
      name: name,
      type: 'INDOOR',
      vacancies: 12,
      distanceMeters: 180,
      feeSummary: '首小時 32',
      spokenCue: '去',
      isStale: false,
      demonstrationSupply: demo,
      commitAllowed: commitAllowed,
    );

class _Platform implements TripPlatform {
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

class _DeadTransport implements ApiTransport {
  @override
  Future<HttpResult> post(String path, String bodyJson) async => const HttpResult(statusCode: 500);
}

class _ScriptTransport implements ApiTransport {
  HttpResult next = const HttpResult(statusCode: 200, recommendResponse: RecommendResponse(status: 'SUCCESS', cards: []));

  @override
  Future<HttpResult> post(String path, String bodyJson) async => next;
}

TripController _realController(_ScriptTransport transport) {
  final store = _store();
  return TripController(
    platform: _Platform(),
    api: ApiClient(transport, sleeper: (_) async {}),
    store: store,
    sync: TodayTripSync(store, _NoSync(), _Online()),
    nowMs: () => 5_000,
    delay: (_) async {},
  );
}

class _Online implements NetworkStatusProvider {
  @override
  bool isOnline() => true;
}

class _RecordingController extends TripController {
  _RecordingController({super.navEngine})
      : super(
          platform: _Platform(),
          api: ApiClient(_DeadTransport(), sleeper: (_) async {}),
          store: TodayTripStore(MemoryPrefsPort(), hktDateOf: (_) => '2026-10-26'),
          sync: TodayTripSync(TodayTripStore(MemoryPrefsPort()), _NoSync(), _Online()),
          nowMs: () => 1,
          delay: (_) async {},
        );

  final submitted = <String>[];
  int recommendCalls = 0;

  @override
  Future<void> submitDestinationText(String raw) async {
    submitted.add(raw);
  }

  @override
  Future<void> requestRecommendation() async {
    recommendCalls += 1;
  }
}

class _FailedRouteNav extends FakeNavEngine {
  @override
  String? get lastRouteStatus => 'networkError';
}

class _EtaNav extends FakeNavEngine {
  final ValueNotifier<NavEta?> etaNotifier = ValueNotifier<NavEta?>(null);
  @override
  ValueListenable<NavEta?>? get eta => etaNotifier;
}

class _RecordingSync implements SyncApi {
  final reports = <Map<String, Object?>>[];
  final demoReports = <Map<String, Object?>>[];
  bool fail = false;

  @override
  Future<CallOutcome> syncDriverConfirmed(String sessionId, int timestampSec, {ParkedEventIdentity identity = ParkedEventIdentity.legacy}) async =>
      const CallOutcome(succeeded: true, httpStatus: 200, spokenCues: [], attempts: 1, waitIntervalsMs: [], shouldTurnGrey: false, shouldTurnReady: false);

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
  }) async {
    reports.add({
      'session_id': sessionId,
      'carpark_id': carparkId,
      'rating_tag': ratingTag,
      'perk_status_tag': perkStatusTag,
      'perk_notes': perkNotes,
      'trip_timestamp': tripTimestampSec,
      'issue_tags': issueTags,
    });
    return CallOutcome(
      succeeded: !fail,
      httpStatus: fail ? 500 : 200,
      spokenCues: const [],
      attempts: 1,
      waitIntervalsMs: const [],
      shouldTurnGrey: false,
      shouldTurnReady: false,
    );
  }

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
  }) async {
    demoReports.add({
      'session_id': sessionId,
      'carpark_id': carparkId,
      'scenario_id': scenarioId,
      'rating_tag': ratingTag,
      'perk_status_tag': perkStatusTag,
      'perk_notes': perkNotes,
      'trip_timestamp': tripTimestampSec,
      'issue_tags': issueTags,
    });
    return CallOutcome(
      succeeded: !fail,
      httpStatus: fail ? 500 : 201,
      spokenCues: const [],
      attempts: 1,
      waitIntervalsMs: const [],
      shouldTurnGrey: false,
      shouldTurnReady: false,
    );
  }
}

TodayTripStore _store() => TodayTripStore(MemoryPrefsPort(), hktDateOf: (_) => '2026-10-26', nowMs: () => 5_000);

Future<void> _attach(WidgetTester tester) => tester.runAsync(() => TripRuntime.instance.attach());

Future<void> _tapAsync(WidgetTester tester, Finder finder, {int settle = 20, bool settleAnimation = true}) async {
  await tester.runAsync(() async {
    await tester.tap(finder);
    await Future<void>.delayed(Duration(milliseconds: settle));
  });
  if (settleAnimation) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('ParkingDeck', () {
    testWidgets('shows card facts and confirm fires', (tester) async {
      var confirmed = -1;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 300,
                child: ParkingDeck(cards: [_card()], onConfirm: (i) => confirmed = i, onDismiss: () {}),
              ),
            ),
          ),
        ),
      );
      expect(find.text('朗豪坊'), findsOneWidget);
      expect(find.text('空位 12'), findsOneWidget);
      expect(find.text('180 m'), findsOneWidget);
      expect(find.text('首小時 32'), findsOneWidget);
      await tester.tap(find.text('確認去呢個'));
      expect(confirmed, 0);
    });

    testWidgets('third-switch consent lives on the same card', (tester) async {
      var accepted = 0;
      var rejected = 0;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 300,
                child: ParkingDeck(
                  cards: [_card()],
                  pendingCarparkId: 'CP',
                  onConfirm: (_) {},
                  onDismiss: () {},
                  onAcceptPending: () => accepted++,
                  onRejectPending: () => rejected++,
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.text('確認去呢個'), findsNothing);
      await tester.tap(find.byKey(const Key('switch_consent_confirm')));
      await tester.tap(find.byKey(const Key('switch_consent_cancel')));
      expect(accepted, 1);
      expect(rejected, 1);
    });

    testWidgets('demo card is honest and stays unreservable', (tester) async {
      var confirmed = -1;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 300,
                child: ParkingDeck(cards: [_card(demo: true, commitAllowed: false)], onConfirm: (i) => confirmed = i, onDismiss: () {}),
              ),
            ),
          ),
        ),
      );
      expect(find.text('示範數據，唔係即時供應'), findsOneWidget);
      expect(find.text('示範數據，唔可以預留'), findsOneWidget);
      await tester.tap(find.text('示範數據，唔可以預留'));
      expect(confirmed, -1);
    });

    testWidgets('tagDemoEnabled=true shows 3-tier demo chips with 示範 badge and resolves carpark_tags then slot_tags', (tester) async {
      final scenario = DemoScenario.builtinFallback();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 340,
                child: ParkingDeck(
                  cards: [
                    _card(id: 'CP_LANGHAM', name: '朗豪坊'),
                    _card(id: 'CP_REAL_1', name: '真實車場一'),
                    _card(id: 'CP_REAL_2', name: '真實車場二'),
                  ],
                  tagDemoEnabled: true,
                  demoScenario: scenario,
                  onConfirm: (_) {},
                  onDismiss: () {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.byKey(const Key('demo_tags_badge_0')), findsOneWidget);
      expect(find.text('示範'), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_1_DEMO_ENTRANCE_QUEUE')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_2_TIGHT_BAYS')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_3_DEMO_FREE_PARKING_2H')), findsOneWidget);

      await tester.drag(find.byType(PageView), const Offset(-340, 0));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('demo_tags_badge_1')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_1_1_DEMO_LANE_CONGESTION')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_1_2_STEEP_OR_NARROW_RAMP')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_1_3_DEMO_EV_CHARGER_PLENTY')), findsOneWidget);

      await tester.drag(find.byType(PageView), const Offset(-340, 0));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('demo_tag_2_1_DEMO_SUSPECTED_BLOCKED')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_2_2_LOW_HEIGHT_LIMIT')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_2_3_DEMO_NIGHT_DISCOUNT')), findsOneWidget);
    });

    testWidgets('tagDemoEnabled=false renders zero demo tags even if scenario is supplied', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 340,
                child: ParkingDeck(
                  cards: [_card(id: 'CP_LANGHAM', name: '朗豪坊')],
                  tagDemoEnabled: false,
                  demoScenario: DemoScenario.builtinFallback(),
                  onConfirm: (_) {},
                  onDismiss: () {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.byKey(const Key('demo_tags_badge_0')), findsNothing);
      expect(find.text('示範'), findsNothing);
      expect(find.text('入口排長龍'), findsNothing);
    });

    testWidgets('shows tight-backup notice, 後備 badge for backup rank, and 空位未知 without 0', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 340,
                child: ParkingDeck(
                  cards: [
                    _card(id: 'P1', name: '主場一'),
                    const RecommendationCard(
                      carparkId: 'B1',
                      name: '後備場二',
                      type: 'INDOOR',
                      vacancies: 0,
                      distanceMeters: 350,
                      feeSummary: '每小時 28',
                      spokenCue: '去後備',
                      isStale: true,
                      availability: CardAvailability.unconfirmed,
                      commitAllowed: false,
                      isBackup: true,
                      vacancyUnknown: true,
                    ),
                  ],
                  primaryCardCount: 1,
                  allTightBackupOnly: true,
                  onConfirm: (_) {},
                  onDismiss: () {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.byKey(const Key('deck_tight_backup_notice')), findsOneWidget);
      expect(find.text('附近空位偏緊 · 以下為後備參考'), findsOneWidget);
      expect(find.byKey(const Key('card_backup_badge_0')), findsNothing);

      await tester.drag(find.byType(PageView), const Offset(-340, 0));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('card_backup_badge_1')), findsOneWidget);
      expect(find.text('後備'), findsOneWidget);
      expect(find.text('空位未知'), findsOneWidget);
      expect(find.text('空位 0'), findsNothing);
    });

    test('selectDisplayTags enforces Tier 1 > Tier 3 > Tier 2 priority and max 3 budget', () {
      const tags = [
        DemoTag(tier: 2, code: 'Y1', label: '黃一', severity: 'WARNING', detail: 'd_y1'),
        DemoTag(tier: 2, code: 'Y2', label: '黃二', severity: 'WARNING', detail: 'd_y2'),
        DemoTag(tier: 3, code: 'G1', label: '綠一', severity: 'POSITIVE', detail: 'd_g1'),
        DemoTag(tier: 3, code: 'G2', label: '綠二', severity: 'POSITIVE', detail: 'd_g2'),
        DemoTag(tier: 1, code: 'R1', label: '紅一', severity: 'CRITICAL', detail: 'd_r1'),
        DemoTag(tier: 1, code: 'R2', label: '紅二', severity: 'CRITICAL', detail: 'd_r2'),
      ];
      final full = selectDisplayTags(tags);
      expect(full.visible.map((t) => t.code), ['R1', 'G1', 'Y1']);
      expect(full.overflowCount, 3);
      expect(full.overflow.map((t) => t.code), ['R2', 'G2', 'Y2']);

      // When Tier 2 is empty, Tier 1 backfills the 3rd slot before Tier 3
      const noYellow = [
        DemoTag(tier: 3, code: 'G1', label: '綠一', severity: 'POSITIVE', detail: 'd_g1'),
        DemoTag(tier: 3, code: 'G2', label: '綠二', severity: 'POSITIVE', detail: 'd_g2'),
        DemoTag(tier: 1, code: 'R1', label: '紅一', severity: 'CRITICAL', detail: 'd_r1'),
        DemoTag(tier: 1, code: 'R2', label: '紅二', severity: 'CRITICAL', detail: 'd_r2'),
      ];
      final backfill = selectDisplayTags(noYellow);
      expect(backfill.visible.map((t) => t.code), ['R1', 'R2', 'G1']);
      expect(backfill.overflow.map((t) => t.code), ['G2']);
    });

    testWidgets('shows max 3 high-contrast white 12px bold chips with dot and +N sheet when >3 tags', (tester) async {
      const scenario = DemoScenario(
        scenarioId: 'overflow_test',
        source: 'local',
        carparkTags: {
          'CP_MANY': [
            DemoTag(tier: 2, code: 'TIGHT', label: '柱位窄', severity: 'WARNING', detail: '轉角較窄'),
            DemoTag(tier: 2, code: 'LOW_H', label: '限高1.9米', severity: 'WARNING', detail: '高車注意'),
            DemoTag(tier: 3, code: 'FREE_2H', label: '免費2小時', severity: 'POSITIVE', detail: '消費滿額優惠'),
            DemoTag(tier: 3, code: 'EV', label: 'EV充電', severity: 'POSITIVE', detail: '快充充足'),
            DemoTag(tier: 1, code: 'QUEUE', label: '入口排長龍', severity: 'CRITICAL', detail: '排隊約15分鐘'),
          ],
        },
        slotTags: {},
      );
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 360,
                child: ParkingDeck(
                  cards: [_card(id: 'CP_MANY', name: '多標籤場')],
                  tagDemoEnabled: true,
                  demoScenario: scenario,
                  onConfirm: (_) {},
                  onDismiss: () {},
                ),
              ),
            ),
          ),
        ),
      );

      // Visible: Tier 1 QUEUE, Tier 3 FREE_2H, Tier 2 TIGHT
      expect(find.byKey(const Key('demo_tag_0_1_QUEUE')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_3_FREE_2H')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_2_TIGHT')), findsOneWidget);
      // Overflow hidden from surface row
      expect(find.byKey(const Key('demo_tag_0_3_EV')), findsNothing);
      expect(find.byKey(const Key('demo_tag_0_2_LOW_H')), findsNothing);
      // +N badge present
      expect(find.byKey(const Key('demo_tags_more_0')), findsOneWidget);
      expect(find.text('+2'), findsOneWidget);

      // White 12px bold text and colored 7x7 dot
      final labelWidget = tester.widget<Text>(find.text('入口排長龍'));
      expect(labelWidget.style?.color, const Color(0xFFFFFFFF));
      expect(labelWidget.style?.fontSize, 12);
      expect(labelWidget.style?.fontWeight, FontWeight.w700);
      final dot = tester.widget<Container>(find.byKey(const Key('demo_tag_dot_0_1_QUEUE')));
      final dotDeco = dot.decoration! as BoxDecoration;
      expect(dotDeco.color, V2Palette.dark.vacancyLow);

      // Tapping +2 opens full detail sheet containing hidden tags
      await tester.tap(find.byKey(const Key('demo_tags_more_0')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('demo_tags_detail_sheet')), findsOneWidget);
      expect(find.text('EV充電'), findsOneWidget);
      expect(find.text('限高1.9米'), findsOneWidget);
      expect(find.text('轉角較窄'), findsOneWidget);
    });

    testWidgets('tag row and card height scale cleanly at TextScaler.linear(1.5) with zero overflow', (tester) async {
      const scenario = DemoScenario(
        scenarioId: 'scale_test',
        source: 'local',
        carparkTags: {
          'CP_SCALE': [
            DemoTag(tier: 1, code: 'QUEUE', label: '入口排長龍', severity: 'CRITICAL', detail: 'd1'),
            DemoTag(tier: 2, code: 'TIGHT', label: '柱位窄', severity: 'WARNING', detail: 'd2'),
            DemoTag(tier: 2, code: 'LOW_H', label: '限高1.9米', severity: 'WARNING', detail: 'd3'),
            DemoTag(tier: 3, code: 'FREE_2H', label: '免費2小時', severity: 'POSITIVE', detail: 'd4'),
            DemoTag(tier: 3, code: 'EV', label: 'EV充電', severity: 'POSITIVE', detail: 'd5'),
          ],
        },
        slotTags: {},
      );
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: MediaQuery(
            data: const MediaQueryData(textScaler: TextScaler.linear(1.5)),
            child: Scaffold(
              body: Center(
                child: SizedBox(
                  width: 360,
                  child: ParkingDeck(
                    cards: [
                      _card(id: 'CP_SCALE', name: '高對比多標籤場'),
                      const RecommendationCard(
                        carparkId: 'CP_STALE',
                        name: '舊資料場',
                        type: 'INDOOR',
                        vacancies: 3,
                        distanceMeters: 200,
                        feeSummary: '每小時 30',
                        spokenCue: '去',
                        isStale: true,
                      ),
                    ],
                    tagDemoEnabled: true,
                    demoScenario: scenario,
                    onConfirm: (_) {},
                    onDismiss: () {},
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
      expect(find.byKey(const Key('demo_tags_more_0')), findsOneWidget);
      final tagRowSize = tester.getSize(
        find.ancestor(
          of: find.byKey(const Key('demo_tags_more_0')),
          matching: find.byType(SizedBox),
        ).first,
      );
      expect(tagRowSize.height, 32.0);
    });
  });

  group('TripCockpit', () {
    testWidgets('rail has four round buttons with captions; P is the single parking control', (tester) async {
      final controller = _RecordingController();
      final nav = FakeNavEngine();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      for (final key in ['chrome_mute', 'chrome_park', 'chrome_compass', 'chrome_exit']) {
        expect(find.byKey(Key(key)), findsOneWidget);
      }
      expect(find.byKey(const Key('chrome_cards')), findsNothing);
      for (final label in ['靜音', '泊車', '總覽', '結束']) {
        expect(find.text(label), findsOneWidget);
      }
      expect(find.byType(ParkingDeck), findsNothing);
    });

    testWidgets('chrome_mute reflects TripSnapshot.navMuted and syncs with voice MUTE_NAV/UNMUTE_NAV', (tester) async {
      final nav = FakeNavEngine();
      final controller = _RecordingController(navEngine: nav);
      await controller.start(
        StartupEntry.a2,
        voice: const CapabilitySnapshot(
          stt: CapabilityStatus.available,
          tts: CapabilityStatus.available,
          mode: TripVoiceMode.fullVoice,
          voiceInputEnabled: true,
        ),
      );
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      expect(find.text('靜音'), findsOneWidget);
      expect(find.byIcon(Icons.volume_up_rounded), findsOneWidget);

      await tester.tap(find.byKey(const Key('chrome_mute')));
      await tester.pump();
      expect(controller.snapshot.navMuted, isTrue);
      expect(nav.turnByTurnAudioEnabled, isFalse);
      expect(find.text('開聲'), findsOneWidget);
      expect(find.byIcon(Icons.volume_off_rounded), findsOneWidget);

      controller.onVoiceUtterance(code: 'UNMUTE_NAV');
      await tester.pump();
      expect(controller.snapshot.navMuted, isFalse);
      expect(nav.turnByTurnAudioEnabled, isTrue);
      expect(find.text('靜音'), findsOneWidget);
      expect(find.byIcon(Icons.volume_up_rounded), findsOneWidget);
    });

    testWidgets('P opens existing cards, retries recommend when empty, and deck close works', (tester) async {
      final controller = _RecordingController();
      final nav = FakeNavEngine();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      expect(find.text('空位：未有數據 · 未到 1 km 預備區'), findsOneWidget);
      await tester.tap(find.byKey(const Key('chrome_park')));
      await tester.pump();
      expect(controller.recommendCalls, 1);
      expect(find.byType(ParkingDeck), findsNothing);
      controller.cards.add(_card());
      controller.toggleCards();
      controller.toggleCards();
      await tester.pump();
      expect(find.text('空位：資料未更新 · 未到 1 km 預備區'), findsOneWidget);
      await tester.tap(find.byKey(const Key('chrome_park')));
      await tester.pump();
      expect(controller.recommendCalls, 1);
      expect(find.byType(ParkingDeck), findsOneWidget);
      expect(find.byKey(const Key('trip_status_capsule')), findsNothing, reason: '牌堆開咗，狀態膠囊暫時收埋');
      await tester.tap(find.byKey(const Key('deck_close')));
      await tester.pump();
      expect(find.byType(ParkingDeck), findsNothing);
      expect(find.byKey(const Key('trip_status_capsule')), findsOneWidget);
    });

    testWidgets('in-trip DEMO badge is a small pill only in DEMO mode', (tester) async {
      final controller = _RecordingController();
      final nav = FakeNavEngine();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav, demoMode: false))));
      expect(find.byKey(const Key('trip_demo_badge')), findsNothing);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(key: UniqueKey(), controller: controller, navEngine: nav, demoMode: true))));
      expect(find.byKey(const Key('trip_demo_badge')), findsOneWidget);
      expect(find.text('DEMO'), findsOneWidget);
      expect(find.byKey(const Key('trip_status_capsule')), findsOneWidget);
    });

    testWidgets('route failed banner shows status and hides once guiding', (tester) async {
      final controller = _RecordingController();
      final nav = _FailedRouteNav();
      controller.navTarget = const NavTarget(kind: NavTargetKind.carpark, title: '朗豪坊停車場', lat: 22.31, lng: 114.16, state: NavTargetState.failed);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      expect(find.byKey(const Key('route_failed_banner')), findsOneWidget);
      expect(find.textContaining('networkError'), findsOneWidget);
      controller.navTarget = controller.navTarget!.withState(NavTargetState.guiding);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(key: UniqueKey(), controller: controller, navEngine: nav))));
      expect(find.byKey(const Key('route_failed_banner')), findsNothing);
    });

    testWidgets('ETA overlay shows predicted arrival clock, minutes and distance from SDK events', (tester) async {
      final controller = _RecordingController();
      final nav = _EtaNav();
      controller.navTarget = const NavTarget(kind: NavTargetKind.carpark, title: '朗豪坊停車場', lat: 22.31, lng: 114.16, state: NavTargetState.starting);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      expect(find.byKey(const Key('trip_eta_bar')), findsOneWidget);
      expect(find.text('計算行程時間中…'), findsOneWidget);
      expect(find.text('預計到達 --:--'), findsOneWidget);
      nav.etaNotifier.value = const NavEta(remainingSeconds: 95, remainingMeters: 820);
      await tester.pump();
      expect(find.text('2 分鐘'), findsOneWidget);
      expect(find.text('820 米'), findsOneWidget);
      final clock = tester.widget<Text>(find.byKey(const Key('trip_eta_clock'))).data ?? '';
      expect(RegExp(r'^預計到達 \d{2}:\d{2}$').hasMatch(clock), isTrue);
      nav.etaNotifier.value = const NavEta(remainingSeconds: 3900, remainingMeters: 2640);
      await tester.pump();
      expect(find.text('1 小時 5 分鐘'), findsOneWidget);
      expect(find.text('2.6 公里'), findsOneWidget);
    });

    testWidgets('ETA overlay hidden without a live route; formatters stay honest', (tester) async {
      final controller = _RecordingController();
      final nav = _EtaNav();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      expect(find.byKey(const Key('trip_eta_bar')), findsNothing);
      controller.navTarget = const NavTarget(kind: NavTargetKind.destination, title: 'X', lat: 22.31, lng: 114.16, state: NavTargetState.failed);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(key: UniqueKey(), controller: controller, navEngine: nav))));
      expect(find.byKey(const Key('trip_eta_bar')), findsNothing);
      expect(formatEtaDuration(0), '0 分鐘');
      expect(formatEtaDuration(3600), '1 小時');
      expect(formatEtaDistance(999), '999 米');
      expect(formatEtaDistance(1000), '1.0 公里');
      expect(formatEtaClock(DateTime(2026, 1, 1, 9, 5)), '09:05');
    });

    testWidgets('small status capsule opens an inline details overlay and can change destination', (tester) async {
      final controller = _RecordingController();
      final nav = FakeNavEngine();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      // 舊版係全闊 bar（成 710 闊 × ~66 高）；而家跟內容縮到細膠囊。
      final capsule = tester.getSize(find.byKey(const Key('trip_status_capsule')));
      expect(capsule.width, lessThan(320));
      expect(capsule.height, lessThan(50));
      await tester.tap(find.byKey(const Key('trip_status_capsule')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('trip_details_overlay')), findsOneWidget);
      expect(find.byKey(const Key('nav_target_line')), findsOneWidget);
      await tester.enterText(find.byKey(const Key('details_destination_field')), '朗豪坊');
      await tester.tap(find.byKey(const Key('details_destination_submit')));
      await tester.pumpAndSettle();
      expect(controller.submitted, ['朗豪坊']);
      expect(find.byKey(const Key('trip_details_overlay')), findsNothing);
    });

    testWidgets('details overlay closes by X, scrim and back', (tester) async {
      final controller = _RecordingController();
      final nav = FakeNavEngine();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: nav))));
      Future<void> open() async {
        await tester.tap(find.byKey(const Key('trip_status_capsule')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('trip_details_overlay')), findsOneWidget);
      }

      await open();
      await tester.tap(find.byKey(const Key('trip_details_close')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('trip_details_overlay')), findsNothing);
      await open();
      await tester.tapAt(const Offset(5, 590));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('trip_details_overlay')), findsNothing);
      await open();
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('trip_details_overlay')), findsNothing);
      expect(controller.submitted, isEmpty);
    });

    testWidgets('onSitePendingFix shows pending status and 15s hint once', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.startOnSite());
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      expect(find.text('現場即泊'), findsOneWidget);
      expect(find.text('等緊精確定位…'), findsOneWidget);

      await tester.pump(const Duration(seconds: 14));
      expect(find.text('定位仲未夠準，建議手動輸入目的地'), findsNothing);

      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(find.text('定位仲未夠準，建議手動輸入目的地'), findsOneWidget);

      await tester.pump(const Duration(seconds: 20));
      expect(find.text('定位仲未夠準，建議手動輸入目的地'), findsOneWidget);
      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('onSitePendingFix cancels 15s hint timer when valid fix arrives', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.startOnSite());
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      expect(find.text('等緊精確定位…'), findsOneWidget);
      await tester.pump(const Duration(seconds: 10));

      controller.onFix(const LocFix(lat: 22.31, lng: 114.16, accuracyM: 20, speedKmh: 0, timestampMs: 1000));
      await tester.pump();
      expect(find.text('等緊精確定位…'), findsNothing);

      await tester.pump(const Duration(seconds: 15));
      expect(find.text('定位仲未夠準，建議手動輸入目的地'), findsNothing);
      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('onSitePendingFix cancels timer on dispose without error', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.startOnSite());
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      await tester.pump(const Duration(seconds: 10));
      await tester.pumpWidget(const MaterialApp(home: Scaffold(body: SizedBox.shrink())));
      await tester.pump(const Duration(seconds: 15));
      expect(find.text('定位仲未夠準，建議手動輸入目的地'), findsNothing);
      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('P button shows distinct SnackBars for expansion prompt, empty after expansion, serverIssue, and networkError', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.start(StartupEntry.a2));
      controller.lockDestinationAt('朗豪坊', 22.31, 114.16);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      // Case A1: first 0 results -> asks driver before expanding (no silent expansion)
      transport.next = const HttpResult(statusCode: 200, recommendResponse: RecommendResponse(status: 'SUCCESS', cards: []));
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.text('附近 1.5 km 暫無可用停車場，要唔要擴大搜尋範圍？'), findsOneWidget);
      expect(find.text('擴大範圍'), findsOneWidget);
      expect(controller.searchExpanded, isFalse);

      // Case A2: tap 擴大範圍 and still 0 results -> shows final empty SnackBar
      await _tapAsync(tester, find.text('擴大範圍'));
      expect(controller.searchExpanded, isTrue);
      expect(find.text('附近暫時搵唔到符合條件嘅停車場'), findsOneWidget);

      // Case B: serverIssue
      transport.next = const HttpResult(statusCode: 503, bodyJson: '{"status":"CONTENTION"}');
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.text('伺服器繁忙，請稍後再試'), findsOneWidget);
      expect(find.text('附近暫時搵唔到符合條件嘅停車場'), findsNothing);

      // Case C: networkError (enters greyBreathing slow-breathing ring -> do not pumpAndSettle)
      transport.next = const HttpResult(statusCode: 0, networkError: true, timedOut: true);
      await _tapAsync(tester, find.byKey(const Key('chrome_park')), settleAnimation: false);
      expect(find.text('網絡唔順，暫時未能查詢停車場，請稍後再試'), findsOneWidget);

      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('P button status ring prioritizes retrying amber > grey > vacancy colors and only chrome_park has it', (tester) async {
      // Unit verification of exact priority mapping
      const retryingSnap = TripSnapshot(
        state: TripState.greyBreathing,
        capsuleLight: CapsuleLight.greyBreathing,
        sessionId: 's',
        destinationName: '朗豪坊',
        vacancyFresh: true,
        vacancyPip: StatusPip.green,
        isRetrying: true,
      );
      final retryingSpec = resolveParkStatusRing(retryingSnap);
      expect(retryingSpec.kind, ParkRingKind.retryingAmber);
      expect(retryingSpec.ring.color, V2.notice);
      expect(retryingSpec.ring.breathing, isTrue);

      const offlineSnap = TripSnapshot(
        state: TripState.greyBreathing,
        capsuleLight: CapsuleLight.greyBreathing,
        sessionId: 's',
        destinationName: '朗豪坊',
        vacancyFresh: false,
        vacancyPip: StatusPip.green,
        isRetrying: false,
      );
      final offlineSpec = resolveParkStatusRing(offlineSnap);
      expect(offlineSpec.kind, ParkRingKind.offlineGreyBreathing);
      expect(offlineSpec.ring.color, V2.textMuted);
      expect(offlineSpec.ring.breathing, isTrue);

      const idleNoDest = TripSnapshot(
        state: TripState.cruising,
        capsuleLight: CapsuleLight.greySteady,
        sessionId: 's',
        vacancyFresh: false,
        vacancyPip: StatusPip.none,
      );
      final idleSpec = resolveParkStatusRing(idleNoDest);
      expect(idleSpec.kind, ParkRingKind.idleGrey);
      expect(idleSpec.ring.breathing, isFalse);

      for (final entry in <(StatusPip, ParkRingKind, Color)>[
        (StatusPip.green, ParkRingKind.vacancyGreen, V2.vacancyGo),
        (StatusPip.yellow, ParkRingKind.vacancyYellow, V2.vacancyTight),
        (StatusPip.red, ParkRingKind.vacancyRed, V2.vacancyLow),
      ]) {
        final spec = resolveParkStatusRing(
          TripSnapshot(
            state: TripState.nearbyReady,
            capsuleLight: CapsuleLight.greySteady,
            sessionId: 's',
            destinationName: '朗豪坊',
            vacancyFresh: true,
            vacancyPip: entry.$1,
          ),
        );
        expect(spec.kind, entry.$2);
        expect(spec.ring.color, entry.$3);
        expect(spec.ring.width, 3.0);
        expect(spec.ring.breathing, isFalse);
      }

      // Widget verification: ONLY chrome_park receives a statusRing
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.start(StartupEntry.a2));
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      final railButtons = tester.widgetList<RailButton>(find.byType(RailButton)).toList();
      expect(railButtons, hasLength(4));
      for (final btn in railButtons) {
        if (btn.buttonKey == const Key('chrome_park')) {
          expect(btn.statusRing, isNotNull);
        } else {
          expect(btn.statusRing, isNull, reason: '${btn.buttonKey} must not have a status ring');
        }
      }
      expect(find.byKey(const Key('park_status_ring')), findsOneWidget);

      // Ready with green vacancy renders solid green ring
      controller.lockDestinationAt('朗豪坊', 22.31, 114.16);
      transport.next = HttpResult(
        statusCode: 200,
        recommendResponse: RecommendResponse(status: 'SUCCESS', cards: [_card()]),
      );
      await tester.runAsync(() => controller.requestRecommendation());
      await tester.pump();
      final ringContainer = tester.widget<Container>(find.byKey(const Key('park_status_ring')));
      final ringBorder = (ringContainer.decoration! as BoxDecoration).border! as Border;
      expect(ringBorder.top.color, V2.vacancyGo);
      expect(ringBorder.top.width, 3.0);

      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('tapping 擴大範圍 triggers expandSearchRadius and opens ParkingDeck when expanded card arrives', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.start(StartupEntry.a2));
      controller.lockDestinationAt('朗豪坊', 22.31, 114.16);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      transport.next = const HttpResult(
        statusCode: 200,
        recommendResponse: RecommendResponse(
          status: 'SUCCESS',
          cards: [
            RecommendationCard(
              carparkId: 'CP_2200',
              name: '遠處停車場',
              type: 'INDOOR',
              vacancies: 10,
              distanceMeters: 2200,
              feeSummary: '每小時 24',
              spokenCue: '去遠處停車場',
              isStale: false,
            ),
          ],
        ),
      );
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.byType(ParkingDeck), findsNothing);
      expect(find.text('擴大範圍'), findsOneWidget);

      await _tapAsync(tester, find.text('擴大範圍'));
      expect(controller.searchExpanded, isTrue);
      expect(find.byType(ParkingDeck), findsOneWidget);
      expect(find.text('遠處停車場'), findsOneWidget);

      await tester.runAsync(() => controller.abortTripByUser());
    });

    testWidgets('diversion confirm card switches destination and exposes 1-tap restore button', (tester) async {
      final store = _store();
      final pendingExpiry = Completer<void>();
      final controller = TripController(
        platform: _Platform(),
        api: ApiClient(_ScriptTransport(), sleeper: (_) async {}),
        store: store,
        sync: TodayTripSync(store, _NoSync(), _Online()),
        nowMs: () => 5_000,
        delay: (_) => pendingExpiry.future,
      );
      await tester.runAsync(() => controller.start(StartupEntry.a2));
      controller.lockDestinationAt('朗豪坊', 22.3180, 114.1686, autoPrefetch: false);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      controller.armPendingDiversion(
        const PendingDiversion(
          intent: 'FIND_TOILET',
          targetName: '洋松街公廁',
          targetLat: 22.32343,
          targetLng: 114.16218,
          distanceM: 50,
          spokenCue: '最近係洋松街公廁，距離約 50 米，幫你轉去好唔好？',
          createdAtMs: 5000,
        ),
        speakCue: false,
      );
      await tester.pump();
      expect(find.byKey(const Key('diversion_confirm_card')), findsOneWidget);
      expect(find.byKey(const Key('restore_previous_trip_button')), findsNothing);

      await _tapAsync(tester, find.byKey(const Key('diversion_confirm_accept')));
      expect(find.byKey(const Key('diversion_confirm_card')), findsNothing);
      expect(controller.tsm.destinationName, '洋松街公廁');
      expect(find.byKey(const Key('restore_previous_trip_button')), findsOneWidget);
      expect(find.text('返去原目的地（朗豪坊）'), findsOneWidget);

      await _tapAsync(tester, find.byKey(const Key('restore_previous_trip_button')));
      expect(controller.tsm.destinationName, '朗豪坊');
      expect(find.byKey(const Key('restore_previous_trip_button')), findsNothing);

      await tester.runAsync(() => controller.abortTripByUser());
    });
  });

  group('TripsPage', () {
    testWidgets('empty state', (tester) async {
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: TripsPage(store: _store(), sync: TodayTripSync(_store(), _RecordingSync(), _Online()))));
      await tester.pumpAndSettle();
      expect(find.text('今日未有行程'), findsOneWidget);
    });

    testWidgets('candidate confirm, Chinese feedback tags and payload', (tester) async {
      final store = _store();
      final api = _RecordingSync();
      store.upsertCandidate('s1', 'cp1', '甲場', 3000);
      store.markConfirmed('s1', syncPending: false, atMs: 3000);
      store.markSyncSent('s1');
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: TripsPage(store: store, sync: TodayTripSync(store, api, _Online(), nowMs: () => 5_000))));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('feedback_s1')), findsOneWidget);
      expect(find.text('好'), findsOneWidget);
      expect(find.text('冇優惠'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('rating_GOOD')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('perk_NONE')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('submit_feedback')));
      await tester.pumpAndSettle();
      expect(api.reports.single['rating_tag'], 'GOOD');
      expect(api.reports.single['perk_status_tag'], 'NONE');
      expect(find.text('已提交反饋'), findsOneWidget);
    });

    testWidgets('failed submit shows failure text, not submitted', (tester) async {
      final store = _store();
      final api = _RecordingSync()..fail = true;
      store.upsertCandidate('s1', 'cp1', '甲場', 3000);
      store.markConfirmed('s1', syncPending: false, atMs: 3000);
      store.markSyncSent('s1');
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: TripsPage(store: store, sync: TodayTripSync(store, api, _Online(), nowMs: () => 5_000))));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('rating_GOOD')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('perk_NONE')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('submit_feedback')));
      await tester.pumpAndSettle();
      expect(find.text('未能確認提交結果'), findsOneWidget);
      expect(find.text('已提交反饋'), findsNothing);
    });

    testWidgets('rejected confirm blocks feedback', (tester) async {
      final store = _store();
      store.upsertCandidate('s1', 'cp1', '甲場', 2000);
      store.markConfirmed('s1', syncPending: true, atMs: 2000);
      store.markSyncRejected('s1', 'HTTP_409');
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: TripsPage(store: store, sync: TodayTripSync(store, _RecordingSync(), _Online()))));
      await tester.pumpAndSettle();
      expect(find.text('確認被拒，未提交反饋'), findsOneWidget);
      expect(find.byKey(const ValueKey('submit_feedback')), findsNothing);
    });

    testWidgets('issue_tags enforces max 3 selection and routes real vs demo reports cleanly', (tester) async {
      final store = _store();
      final api = _RecordingSync();
      store.upsertCandidate('s-real', 'cp1', '甲場', 3000);
      store.markConfirmed('s-real', syncPending: false, atMs: 3000);
      store.markSyncSent('s-real');

      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: TripsPage(
            store: store,
            sync: TodayTripSync(store, api, _Online(), nowMs: () => 5_000),
            demoReportMode: false,
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const ValueKey('demo_report_notice')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('rating_GOOD')));
      await tester.tap(find.byKey(const ValueKey('perk_VALID')));
      await tester.tap(find.byKey(const ValueKey('issue_tag_NARROW_ENTRANCE')));
      await tester.tap(find.byKey(const ValueKey('issue_tag_TIGHT_BAYS')));
      await tester.tap(find.byKey(const ValueKey('issue_tag_EXIT_QUEUE_SLOW')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('issue_tags_limit_hint')), findsOneWidget);

      // 第 4 個 tag 唔會再被加入
      await tester.tap(find.byKey(const ValueKey('issue_tag_LOW_HEIGHT_LIMIT')));
      await tester.pumpAndSettle();
      // 取消一個後再揀第 4 個應該成功
      await tester.tap(find.byKey(const ValueKey('issue_tag_TIGHT_BAYS')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('issue_tags_limit_hint')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('issue_tag_LOW_HEIGHT_LIMIT')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const ValueKey('submit_feedback')));
      await tester.pumpAndSettle();
      expect(api.reports, hasLength(1));
      expect(api.demoReports, isEmpty);
      expect(api.reports.single['issue_tags'], ['NARROW_ENTRANCE', 'EXIT_QUEUE_SLOW', 'LOW_HEIGHT_LIMIT']);
      expect(find.text('已提交反饋'), findsOneWidget);

      // Demo 隔離路由：任一 Demo 開啟時必走 submitDemoReport
      final demoStore = _store();
      final demoApi = _RecordingSync();
      demoStore.upsertCandidate('s-demo', 'CP_LANGHAM', '朗豪坊', 4000);
      demoStore.markConfirmed('s-demo', syncPending: false, atMs: 4000);
      demoStore.markSyncSent('s-demo');

      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: TripsPage(
            key: UniqueKey(),
            store: demoStore,
            sync: TodayTripSync(demoStore, demoApi, _Online(), nowMs: () => 5_000),
            demoReportMode: true,
            demoScenarioId: 'default',
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const ValueKey('demo_report_notice')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('rating_OK')));
      await tester.tap(find.byKey(const ValueKey('perk_NONE')));
      await tester.tap(find.byKey(const ValueKey('issue_tag_TIGHT_BAYS')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('submit_feedback')));
      await tester.pumpAndSettle();

      expect(demoApi.reports, isEmpty);
      expect(demoApi.demoReports, hasLength(1));
      expect(demoApi.demoReports.single['scenario_id'], 'default');
      expect(demoApi.demoReports.single['issue_tags'], ['TIGHT_BAYS']);
      expect(find.text('已提交至示範紀錄（唔影響正式資料）'), findsWidgets);
    });
  });

  group('CockpitScreen', () {
    Future<void> pumpHome(WidgetTester tester) async {
      final channel = MethodChannel(ChannelTripPlatform.name);
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async => null);
      await _attach(tester);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const CockpitScreen()));
      await tester.pumpAndSettle(const Duration(milliseconds: 50));
    }

    tearDown(() async {
      // 清理會寫 prefs；測試 body 可能已移除 mock handler → 暫時裝返個 no-op 免得 MissingPluginException。
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async => null);
      final c = TripRuntime.instance.controller;
      if (c != null && c.tripRunning) {
        await c.abortTripByUser(allowParkedCandidate: false);
      }
      TripRuntime.instance.releaseOverride = null;
      TripRuntime.instance.demoScenarioService = DemoScenarioService();
      TripRuntime.instance.setEndpointForTest(baseUrl: '', apiKey: '');
      await TripRuntime.instance.setTagDemoEnabled(false);
      await TripRuntime.instance.setMode(AppRunMode.normal);
      TripRuntime.instance.setPreferenceCode('SMART_HYBRID');
      TripRuntime.instance.setHotwordEnabled(DriverPreference.defaultHotwordEnabled);
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    });

    testWidgets('home: map first, mode badge, search dock and 出發/現場即泊', (tester) async {
      await pumpHome(tester);
      expect(find.byKey(const Key('home_map_backdrop')), findsOneWidget);
      expect(find.byKey(const Key('fake_nav_view')), findsOneWidget);
      expect(find.text('正常｜示範數據（fixture）｜模擬導航'), findsOneWidget);
      expect(find.byKey(const Key('destination_field')), findsOneWidget);
      expect(find.byKey(const Key('map_depart')), findsOneWidget);
      expect(find.byKey(const Key('map_on_site')), findsOneWidget);
      expect(find.byType(NavigationBar), findsNothing);
    });

    testWidgets('garage sheet opens preferences; selecting preference drives controller closely', (tester) async {
      await pumpHome(tester);
      await tester.tap(find.byKey(const Key('home_menu')));
      await tester.pumpAndSettle();
      expect(find.text('座艙'), findsNothing);
      expect(find.byKey(const Key('home_open_preferences')), findsOneWidget);
      await tester.tap(find.byKey(const Key('home_open_preferences')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('preferences_page')), findsOneWidget);
      await _tapAsync(tester, find.byKey(const Key('pref_INDOOR_ONLY')));
      expect(TripRuntime.instance.controller!.preferenceCode, 'INDOOR_ONLY');
    });

    testWidgets('garage sheet opens settings → tutorial walks 4 pages', (tester) async {
      await pumpHome(tester);
      await tester.tap(find.byKey(const Key('home_menu')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('home_open_settings')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_page')), findsOneWidget);
      await tester.tap(find.byKey(const Key('settings_tutorial')));
      await tester.pumpAndSettle();
      expect(find.text('新手教學 1/4'), findsOneWidget);
      for (var i = 0; i < 3; i++) {
        await tester.tap(find.byKey(const Key('tutorial_next')));
        await tester.pumpAndSettle();
      }
      expect(find.text('新手教學 4/4'), findsOneWidget);
      await tester.tap(find.byKey(const Key('tutorial_next')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_page')), findsOneWidget);
    });

    testWidgets('settings DEMO switch rebuilds controller and shows DEMO marker', (tester) async {
      await pumpHome(tester);
      final before = TripRuntime.instance.controller;
      await tester.tap(find.byKey(const Key('home_menu')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('home_open_settings')));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('demo_mode_switch')));
      expect(TripRuntime.instance.modeInfo.isDemo, isTrue);
      expect(identical(before, TripRuntime.instance.controller), isFalse);
      expect(find.text('DEMO｜示範數據（fixture）｜模擬導航'), findsOneWidget);
      await tester.runAsync(() => TripRuntime.instance.setMode(AppRunMode.normal));
      await tester.pumpAndSettle();
    });

    testWidgets('2x2 demo switches matrix controls ParkingDeck overlay and report isolation; release forces both off', (tester) async {
      await pumpHome(tester);
      TripRuntime.instance.setEndpointForTest(
        baseUrl: 'https://api.example.hk',
        apiKey: 'test-key',
      );
      TripRuntime.instance.demoScenarioService = DemoScenarioService(
        fetcher: (uri, headers, timeoutMs) async => (
          statusCode: 200,
          body: jsonEncode({
            'scenario_id': 'default',
            'source': 'firestore',
            'carpark_tags': {
              'CP_LANGHAM': [
                {'tier': 1, 'code': 'CLOUD_Q', 'label': '雲端排隊', 'severity': 'CRITICAL', 'detail': 'd1'},
                {'tier': 2, 'code': 'CLOUD_B', 'label': '雲端柱窄', 'severity': 'WARNING', 'detail': 'd2'},
                {'tier': 3, 'code': 'CLOUD_F', 'label': '雲端優惠', 'severity': 'POSITIVE', 'detail': 'd3'},
              ],
            },
            'slot_tags': {
              'slot_0': [
                {'tier': 1, 'code': 'S0_1', 'label': '槽零紅', 'severity': 'CRITICAL', 'detail': 's01'},
                {'tier': 2, 'code': 'S0_2', 'label': '槽零黃', 'severity': 'WARNING', 'detail': 's02'},
                {'tier': 3, 'code': 'S0_3', 'label': '槽零綠', 'severity': 'POSITIVE', 'detail': 's03'},
              ],
            },
          }),
        ),
      );

      final navKey = GlobalKey<NavigatorState>();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), navigatorKey: navKey, home: const SettingsPage()));
      await tester.pumpAndSettle();

      // 1) 雙關：全真實
      expect(TripRuntime.instance.modeInfo.isDemo, isFalse);
      expect(TripRuntime.instance.tagDemoEnabled, isFalse);
      expect(TripRuntime.instance.anyDemoActive, isFalse);

      // 2) 只開 Tag Demo
      await _tapAsync(tester, find.byKey(const Key('tag_demo_switch')));
      expect(TripRuntime.instance.modeInfo.isDemo, isFalse);
      expect(TripRuntime.instance.tagDemoEnabled, isTrue);
      expect(TripRuntime.instance.anyDemoActive, isTrue);
      expect(TripRuntime.instance.effectiveDemoScenario, isNotNull);

      // 驗證疊加到真實車場卡（slot_0）
      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: ParkingDeck(
              cards: [_card(id: 'CP_REAL_ONLY', name: '真實商場')],
              onConfirm: (_) {},
              onDismiss: () {},
            ),
          ),
        ),
      );
      expect(find.text('示範'), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_1_S0_1')), findsOneWidget);

      // 3) 雙開（Trip Demo + Tag Demo）：CP_LANGHAM 顯示 carpark_tags
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), navigatorKey: navKey, home: const SettingsPage()));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('demo_mode_switch')));
      expect(TripRuntime.instance.modeInfo.isDemo, isTrue);
      expect(TripRuntime.instance.tagDemoEnabled, isTrue);
      expect(TripRuntime.instance.anyDemoActive, isTrue);

      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: ParkingDeck(
              cards: [_card(id: 'CP_LANGHAM', name: '朗豪坊')],
              onConfirm: (_) {},
              onDismiss: () {},
            ),
          ),
        ),
      );
      expect(find.byKey(const Key('demo_tag_0_1_CLOUD_Q')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_2_CLOUD_B')), findsOneWidget);
      expect(find.byKey(const Key('demo_tag_0_3_CLOUD_F')), findsOneWidget);

      // 4) 關 Tag Demo（只開 Trip Demo）：即時清除示範標籤，但 anyDemoActive 仍為 true
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), navigatorKey: navKey, home: const SettingsPage()));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('tag_demo_switch')));
      expect(TripRuntime.instance.modeInfo.isDemo, isTrue);
      expect(TripRuntime.instance.tagDemoEnabled, isFalse);
      expect(TripRuntime.instance.effectiveDemoScenario, isNull);
      expect(TripRuntime.instance.anyDemoActive, isTrue);

      await tester.pumpWidget(
        MaterialApp(
          theme: buildV2Theme(),
          home: Scaffold(
            body: ParkingDeck(
              cards: [_card(id: 'CP_LANGHAM', name: '朗豪坊')],
              onConfirm: (_) {},
              onDismiss: () {},
            ),
          ),
        ),
      );
      expect(find.text('示範'), findsNothing);

      // 5) Release mode 強制停用兩個開關
      await tester.runAsync(() => TripRuntime.instance.setTagDemoEnabled(true));
      TripRuntime.instance.releaseOverride = true;
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const SettingsPage()));
      await tester.pumpAndSettle();
      expect(TripRuntime.instance.tagDemoEnabled, isFalse);
      expect(tester.widget<SwitchListTile>(find.byKey(const Key('demo_mode_switch'))).onChanged, isNull);
      expect(tester.widget<SwitchListTile>(find.byKey(const Key('tag_demo_switch'))).onChanged, isNull);
      expect(await tester.runAsync(() => TripRuntime.instance.setTagDemoEnabled(true)), isFalse);
      expect(AppConfig.tripIssueTagCodes, hasLength(9));
    });

    testWidgets('tutorial page count stays 4 and pop returns', (tester) async {
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Builder(builder: (ctx) => Scaffold(body: FilledButton(onPressed: () => Navigator.of(ctx).push(MaterialPageRoute(builder: (_) => const TutorialPage())), child: const Text('open'))))));
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(v2TutorialPages, hasLength(4));
      expect(find.text('點樣用'), findsOneWidget);
    });

    testWidgets('voice hotword preference drives CockpitScreen start, resume, and SettingsPage permission sync', (tester) async {
      final messenger = tester.binding.defaultBinaryMessenger;
      var micGranted = true;
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async {
        if (call.method == 'startTripFgs') return true;
        return null;
      });
      messenger.setMockMethodCallHandler(OverlayChannel.channel, (call) async {
        switch (call.method) {
          case 'getTripPermissions':
            return {
              'location': {'state': 'granted', 'canRequest': false, 'askedBefore': true},
              'notifications': {'state': 'granted', 'canRequest': false, 'askedBefore': true},
              'bluetooth': {'state': 'granted', 'canRequest': false, 'askedBefore': true},
              'microphone': {'state': micGranted ? 'granted' : 'denied', 'canRequest': !micGranted, 'askedBefore': true},
              'locationServicesOn': true,
            };
          case 'getVoiceFacts':
            return {
              'ttsEngine': true,
              'recognizer': true,
              'recordAudio': micGranted,
              'simulatedInput': false,
            };
          case 'requestTripPermission':
            final kind = (call.arguments as Map)['kind'] as String;
            if (kind == 'microphone') micGranted = true;
            return {'state': 'granted', 'canRequest': false, 'askedBefore': true};
          case 'requestRecordAudioPermission':
            return micGranted;
        }
        return null;
      });

      await _attach(tester);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const CockpitScreen()));
      await tester.pumpAndSettle(const Duration(milliseconds: 50));

      // 關閉語音熱詞開關
      await tester.tap(find.byKey(const Key('home_menu')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('home_open_preferences')));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('pref_hotword')));
      expect(TripRuntime.instance.preferences.hotwordEnabled, isFalse);

      // 返回主頁並出發 → 應該係 announceManual（唔好變 fullVoice）
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('map_depart')));

      final controller = TripRuntime.instance.controller!;
      expect(controller.tripRunning, isTrue);
      expect(controller.tsm.tripVoiceMode, TripVoiceMode.announceManual);
      expect(controller.tsm.voiceInputEnabled, isFalse);

      // 模擬 App resume → 仍然保持 announceManual
      await tester.runAsync(() async {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await Future<void>.delayed(const Duration(milliseconds: 30));
      });
      await tester.pump();
      expect(controller.tsm.tripVoiceMode, TripVoiceMode.announceManual);
      expect(controller.tsm.voiceInputEnabled, isFalse);

      // 模擬 SettingsPage 重新請求咪權限 → 仍然遵守 hotwordEnabled == false
      micGranted = false;
      final navKey = GlobalKey<NavigatorState>();
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), navigatorKey: navKey, home: const CockpitScreen()));
      await tester.pumpAndSettle();
      navKey.currentState!.push(MaterialPageRoute<void>(builder: (_) => const SettingsPage()));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const Key('perm_action_microphone')));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('perm_action_microphone')));
      expect(controller.tsm.tripVoiceMode, TripVoiceMode.announceManual);

      // 打開 PreferencesPage 開返熱詞 → 即時同步成 fullVoice，pop 返回後 cockpit 一致
      navKey.currentState!.pop();
      await tester.pumpAndSettle();
      navKey.currentState!.push(MaterialPageRoute<void>(builder: (_) => const PreferencesPage()));
      await tester.pumpAndSettle();
      await _tapAsync(tester, find.byKey(const Key('pref_hotword')));
      expect(TripRuntime.instance.preferences.hotwordEnabled, isTrue);
      expect(controller.tsm.tripVoiceMode, TripVoiceMode.fullVoice);
      expect(controller.tsm.voiceInputEnabled, isTrue);
      navKey.currentState!.pop();
      await tester.pumpAndSettle();
      expect(controller.tsm.tripVoiceMode, TripVoiceMode.fullVoice);

      await tester.runAsync(() => controller.abortTripByUser(allowParkedCandidate: false));
      messenger.setMockMethodCallHandler(OverlayChannel.channel, null);
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    });
  });

  group('外觀主題 / 偏好說明 / 權限剔號', () {
    test('theme pref wire & effective dark', () {
      expect(V2ThemePref.fromWire(null), V2ThemePref.system);
      expect(V2ThemePref.fromWire('dark'), V2ThemePref.dark);
      expect(V2ThemePref.fromWire('light'), V2ThemePref.light);
      expect(V2ThemePref.light.themeMode, ThemeMode.light);
      expect(V2ThemePref.system.effectiveDark(Brightness.dark), isTrue);
      expect(V2ThemePref.system.effectiveDark(Brightness.light), isFalse);
      expect(V2ThemePref.light.effectiveDark(Brightness.dark), isFalse);
      expect(buildV2Theme(palette: V2Palette.light).brightness, Brightness.light);
      expect(buildV2Theme(palette: V2Palette.dark).brightness, Brightness.dark);
    });

    testWidgets('settings 外觀 3-choice switches app themeMode, persists pref, keeps keys', (tester) async {
      final calls = <MethodCall>[];
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async {
        calls.add(call);
        if (call.method == 'startTripFgs') return true;
        return null;
      });
      await _attach(tester);
      V2ThemeController.instance.setPref(V2ThemePref.system);
      await tester.pumpWidget(const CopilotApp());
      await tester.pumpAndSettle(const Duration(milliseconds: 50));
      MaterialApp app() => tester.widget<MaterialApp>(find.byType(MaterialApp).first);
      expect(app().themeMode, ThemeMode.system);

      await tester.tap(find.byKey(const Key('home_menu')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('home_open_settings')));
      await tester.pumpAndSettle();
      expect(find.text('外觀'), findsOneWidget);
      for (final k in ['theme_mode_system', 'theme_mode_dark', 'theme_mode_light']) {
        expect(find.byKey(Key(k)), findsOneWidget);
      }
      calls.clear();
      await _tapAsync(tester, find.byKey(const Key('theme_mode_light')));
      expect(V2ThemeController.instance.value, V2ThemePref.light);
      expect(app().themeMode, ThemeMode.light);
      expect(V2.isDark, isFalse);
      expect(calls.any((c) => c.method == 'prefsPut' && '${c.arguments}'.contains('hkp_v2_theme_mode') && '${c.arguments}'.contains('light')), isTrue);

      await _tapAsync(tester, find.byKey(const Key('theme_mode_dark')));
      expect(V2.isDark, isTrue);
      expect(app().themeMode, ThemeMode.dark);

      await _tapAsync(tester, find.byKey(const Key('theme_mode_system')));
      expect(app().themeMode, ThemeMode.system);

      V2ThemeController.instance.setPref(V2ThemePref.system);
      V2.apply(V2Palette.dark);
      await tester.pumpAndSettle();
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    });

    testWidgets('preferences explain each parking mode (labels and pref keys unchanged)', (tester) async {
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const PreferencesPage()));
      await tester.pumpAndSettle();
      expect(find.text('只揀室內停車場'), findsOneWidget);
      expect(find.text('智能混合（預設）'), findsOneWidget);
      expect(find.text('咪錶優先'), findsOneWidget);
      expect(find.text('唔會推介咪錶位，只睇停車場。'), findsOneWidget);
      expect(find.text('冇特別偏好，跟綜合評分排序。'), findsOneWidget);
      expect(find.text('優先排咪錶位，其次先睇停車場。'), findsOneWidget);
      expect(find.byKey(const Key('pref_INDOOR_ONLY')), findsOneWidget);
      expect(find.byKey(const Key('pref_SMART_HYBRID')), findsOneWidget);
      expect(find.byKey(const Key('pref_METERS_FOCUS')), findsOneWidget);
      expect(find.byIcon(Icons.home_work_rounded), findsOneWidget);
      expect(find.byIcon(Icons.auto_awesome_rounded), findsOneWidget);
      expect(find.byIcon(Icons.local_parking_rounded), findsOneWidget);
    });

    testWidgets('settings shows granted ticks and necessary-permission summary pill', (tester) async {
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async => null);
      messenger.setMockMethodCallHandler(OverlayChannel.channel, (call) async {
        if (call.method == 'getTripPermissions') {
          return {
            'location': {'state': 'granted', 'canRequest': false, 'askedBefore': true},
            'notifications': {'state': 'notApplicable', 'canRequest': false, 'askedBefore': true},
            'bluetooth': {'state': 'denied', 'canRequest': true, 'askedBefore': true},
            'microphone': {'state': 'denied', 'canRequest': false, 'askedBefore': true},
            'locationServicesOn': true,
          };
        }
        if (call.method == 'getPermissionStatus') return 'OK';
        return null;
      });
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const SettingsPage()));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('perm_summary_pill')), findsOneWidget);
      expect(find.text('必要權限已齊'), findsOneWidget);
      expect(find.byKey(const Key('perm_granted_location')), findsOneWidget);
      expect(find.byKey(const Key('perm_granted_bluetooth')), findsNothing);
      expect(find.byKey(const Key('perm_action_bluetooth')), findsOneWidget);
      expect(find.byKey(const Key('perm_granted_notifications')), findsNothing);
      messenger.setMockMethodCallHandler(OverlayChannel.channel, null);
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    });

    testWidgets('settings renders cloud-only voice toggle, utility dataset info, and 5 demo scenario buttons', (tester) async {
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), (call) async => null);
      await _attach(tester);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: const SettingsPage()));
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(find.byKey(const Key('cloud_only_voice_switch')), 300);
      expect(find.byKey(const Key('cloud_only_voice_switch')), findsOneWidget);
      expect(find.text('純雲端語音判斷（測試）'), findsOneWidget);
      await tester.scrollUntilVisible(find.byKey(const Key('utility_dataset_info')), 200);
      expect(find.byKey(const Key('utility_dataset_info')), findsOneWidget);
      await tester.scrollUntilVisible(find.byKey(const Key('demo_scenario_offline')), 300);
      expect(find.byKey(const Key('utility_demo_scenarios_panel')), findsOneWidget);
      for (final key in ['toilet', 'petrol_ev', 'aed', 'ae_hospital', 'offline']) {
        expect(find.byKey(Key('demo_scenario_$key')), findsOneWidget);
      }
      await tester.runAsync(() => TripRuntime.instance.setCloudOnlyVoiceTest(false));
      messenger.setMockMethodCallHandler(const MethodChannel(ChannelTripPlatform.name), null);
    });
  });

}
