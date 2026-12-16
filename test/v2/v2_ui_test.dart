import 'package:copilot/app/app_mode.dart';
import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/nav/fake_nav_engine.dart';
import 'package:copilot/core/nav/nav_engine.dart';
import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/net/recommend_response.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/trip/sync_api.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_ports.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:copilot/core/voice/zh_hk_templates.dart';
import 'package:copilot/platform/trip_platform_channel.dart';
import 'package:copilot/v2/cockpit_screen.dart';
import 'package:copilot/v2/parking_deck.dart';
import 'package:copilot/v2/preferences_page.dart';
import 'package:copilot/v2/settings_page.dart';
import 'package:copilot/v2/theme.dart';
import 'package:copilot/v2/trip_cockpit.dart';
import 'package:copilot/v2/trips_page.dart';
import 'package:copilot/v2/tutorial_page.dart';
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
  _RecordingController()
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
  }) async {
    reports.add({
      'session_id': sessionId,
      'carpark_id': carparkId,
      'rating_tag': ratingTag,
      'perk_status_tag': perkStatusTag,
      'perk_notes': perkNotes,
      'trip_timestamp': tripTimestampSec,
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
}

TodayTripStore _store() => TodayTripStore(MemoryPrefsPort(), hktDateOf: (_) => '2026-10-26', nowMs: () => 5_000);

Future<void> _attach(WidgetTester tester) => tester.runAsync(() => TripRuntime.instance.attach());

Future<void> _tapAsync(WidgetTester tester, Finder finder, {int settle = 20}) async {
  await tester.runAsync(() async {
    await tester.tap(finder);
    await Future<void>.delayed(Duration(milliseconds: settle));
  });
  await tester.pumpAndSettle();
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

    testWidgets('P button shows distinct SnackBars for 0 results, serverIssue, and networkError', (tester) async {
      final transport = _ScriptTransport();
      final controller = _realController(transport);
      await tester.runAsync(() => controller.start(StartupEntry.a2));
      controller.lockDestinationAt('朗豪坊', 22.31, 114.16);
      await tester.pumpWidget(MaterialApp(theme: buildV2Theme(), home: Scaffold(body: TripCockpit(controller: controller, navEngine: FakeNavEngine()))));

      // Case A: 0 results
      transport.next = const HttpResult(statusCode: 200, recommendResponse: RecommendResponse(status: 'SUCCESS', cards: []));
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.text('附近暫時搵唔到符合條件嘅停車場'), findsOneWidget);

      // Case B: serverIssue
      transport.next = const HttpResult(statusCode: 503, bodyJson: '{"status":"CONTENTION"}');
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.text('伺服器繁忙，請稍後再試'), findsOneWidget);
      expect(find.text('附近暫時搵唔到符合條件嘅停車場'), findsNothing);

      // Case C: networkError
      transport.next = const HttpResult(statusCode: 0, networkError: true, timedOut: true);
      await _tapAsync(tester, find.byKey(const Key('chrome_park')));
      expect(find.text('網絡唔順，暫時未能查詢停車場，請稍後再試'), findsOneWidget);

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
      final c = TripRuntime.instance.controller;
      if (c != null && c.tripRunning) {
        await c.abortTripByUser(allowParkedCandidate: false);
      }
      TripRuntime.instance.releaseOverride = null;
      TripRuntime.instance.setPreferenceCode('SMART_HYBRID');
      TripRuntime.instance.setHotwordEnabled(DriverPreference.defaultHotwordEnabled);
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
}
