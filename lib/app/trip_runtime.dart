import 'dart:async';

import 'demo_trip.dart';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'app_mode.dart';

import '../core/constants/app_config.dart';
import '../core/constants/native_config.dart';
import '../core/demo/demo_scenario_service.dart';
import '../core/nav/fake_nav_engine.dart';
import '../core/nav/google_nav_engine.dart';
import '../core/nav/nav_engine.dart';
import '../core/net/api_client.dart';
import '../core/net/api_endpoint_policy.dart';
import '../core/net/channel_fixture_transport.dart';
import '../core/net/http_api_transport.dart';
import '../core/platform/channel_prefs_port.dart';
import '../core/preferences/preference_manager.dart';
import '../core/poi/local_poi_trie.dart';
import '../core/poi/poi_name_resolver.dart';
import '../core/poi/stt_typo.dart';
import '../core/scoring/scoring_config_sync_service.dart';
import '../core/trip/api_client_sync_api.dart';
import '../core/trip/today_trip_store.dart';
import '../core/trip/today_trip_sync.dart';
import '../core/trip/trip_controller.dart';
import '../core/utility/utility_dataset_store.dart';
import '../core/voice/wake_word_models.dart';
import '../platform/trip_platform_channel.dart';

class TripRuntime {
  TripRuntime._();

  static final TripRuntime instance = TripRuntime._();

  TripController? controller;
  TodayTripStore? store;
  TodayTripSync? sync;
  ChannelTripPlatform? platform;
  NavEngine? navEngine;
  Future<void>? _attachFuture;

  Future<void> attach() {
    final current = _attachFuture;
    if (current != null) return current;
    final future = _attach();
    _attachFuture = future;
    return future.catchError((Object error, StackTrace stack) {
      if (identical(_attachFuture, future)) _attachFuture = null;
      Error.throwWithStackTrace(error, stack);
    });
  }

  static const String modePrefKey = 'hkp_app_mode';
  static const String tagDemoPrefKey = 'hkp_tag_demo_enabled';
  static const String cloudOnlyVoicePrefKey = 'hkp_cloud_only_voice_test';
  static const String preferencePrefKey = 'hkp_driver_preference';
  static const String hotwordPrefKey = 'hkp_hotword_enabled';
  static const String wakeWordModePrefKey = 'hkp_wake_word_mode';

  /// 測試用：模擬 release build（DEMO 被禁）。
  @visibleForTesting
  bool? releaseOverride;

  /// 測試用：覆寫雲端示範標籤服務。
  @visibleForTesting
  DemoScenarioService demoScenarioService = DemoScenarioService();

  /// 離線公共設施資料集快取（`assets/utility/` 7 類 JSON + `manifest.json`）。
  UtilityDatasetStore utilityStore = UtilityDatasetStore();

  /// 非阻塞遠端評分權重同步服務（`GET /v1/scoring/config`＋本地快取）。
  ScoringConfigSyncService scoringConfigSync = ScoringConfigSyncService();

  /// 測試用：覆寫已附著 runtime 嘅 baseUrl／apiKey，驗證 Tag Demo 雲端拉取與回報路由。
  @visibleForTesting
  void setEndpointForTest({required String baseUrl, required String apiKey}) {
    _baseUrl = baseUrl;
    _apiKey = apiKey;
  }

  AppRunMode _mode = AppRunMode.normal;
  bool _configUseRealApi = false;
  bool _configUseRealNav = false;
  bool _configUseSimLocation = false;
  String _baseUrl = '';
  String _apiKey = '';
  ChannelPrefsPort? _prefs;
  PoiNameResolver? _resolver;
  int _tagDemoFetchSeq = 0;

  /// 每次重建 controller（切模式）+1，畫面據此重新訂閱。
  final ValueNotifier<int> generation = ValueNotifier<int>(0);

  /// 獨立 Tag Demo 開關狀態；release build 永遠視為 false。
  final ValueNotifier<bool> tagDemoEnabledNotifier = ValueNotifier<bool>(false);

  /// 當前生效嘅雲端／保底示範標籤（Tag Demo 關閉時為 null）。
  final ValueNotifier<DemoScenario?> activeDemoScenario = ValueNotifier<DemoScenario?>(null);

  /// 設定頁「純雲端語音判斷（測試）」開關（預設 false，release 版強制停用）。
  final ValueNotifier<bool> cloudOnlyVoiceTestNotifier = ValueNotifier<bool>(false);

  /// 共享偏好單一來源（泊車口味＋語音熱詞開關），供設定／偏好／座艙同步讀取。
  final PreferenceManager preferences = PreferenceManager();

  /// Step 3C: English `"Hey Parking"` 3-way wake-word mode, live status & telemetry ring buffer.
  final ValueNotifier<WakeWordEngineMode> wakeWordModeNotifier =
      ValueNotifier<WakeWordEngineMode>(WakeWordEngineMode.defaultMode);
  final ValueNotifier<WakeWordStatus> wakeWordStatusNotifier =
      ValueNotifier<WakeWordStatus>(WakeWordStatus.initial());
  final ValueNotifier<List<WakeWordTelemetryEntry>> wakeWordTelemetryNotifier =
      ValueNotifier<List<WakeWordTelemetryEntry>>(const []);

  String _preferenceCode = DriverPreference.defaultPreference.code;
  bool _hotwordEnabled = DriverPreference.defaultHotwordEnabled;

  /// 偏好嘅唯一來源：持久化喺 prefs，重建 controller 時沿用；只影響下一次 recommend，唔觸發重建。
  String get preferenceCode => _preferenceCode;

  bool get hotwordEnabled => _hotwordEnabled;

  WakeWordEngineMode get wakeWordMode => wakeWordModeNotifier.value;

  void setPreferenceCode(String code) {
    final parsed = DriverPreference.fromWire(code);
    final valid = parsed.code;
    _preferenceCode = valid;
    preferences.preference = parsed;
    _prefs?.putString(preferencePrefKey, valid);
    controller?.preferenceCode = valid;
  }

  void setHotwordEnabled(bool enabled) {
    _hotwordEnabled = enabled;
    preferences.hotwordEnabled = enabled;
    _prefs?.putString(hotwordPrefKey, enabled ? 'true' : 'false');
    if (!enabled) {
      preferences.wakeWordMode = WakeWordEngineMode.offTapToTalk;
      wakeWordModeNotifier.value = WakeWordEngineMode.offTapToTalk;
      _prefs?.putString(wakeWordModePrefKey, WakeWordEngineMode.offTapToTalk.wireName);
      final tripPlatform = platform;
      if (tripPlatform != null) {
        unawaited(
          tripPlatform
              .setWakeWordMode(WakeWordEngineMode.offTapToTalk)
              .then((status) => wakeWordStatusNotifier.value = status)
              .catchError((Object _) => WakeWordStatus.initial()),
        );
      }
    }
  }

  Future<WakeWordStatus> setWakeWordMode(WakeWordEngineMode mode) async {
    await attach();
    wakeWordModeNotifier.value = mode;
    preferences.wakeWordMode = mode;
    if (mode.isWakeWordActive) {
      _hotwordEnabled = true;
      preferences.hotwordEnabled = true;
      _prefs?.putString(hotwordPrefKey, 'true');
    }
    _prefs?.putString(wakeWordModePrefKey, mode.wireName);
    WakeWordStatus status = WakeWordStatus.initial(configuredMode: mode);
    final tripPlatform = platform;
    if (tripPlatform != null) {
      try {
        status = await tripPlatform.setWakeWordMode(mode);
      } on MissingPluginException {
        status = WakeWordStatus.initial(configuredMode: mode);
      } on PlatformException {
        status = WakeWordStatus.initial(configuredMode: mode);
      }
    }
    wakeWordStatusNotifier.value = status;
    await refreshWakeWordTelemetry();
    return status;
  }

  Future<void> refreshWakeWordState() async {
    final tripPlatform = platform;
    if (tripPlatform == null) return;
    try {
      wakeWordStatusNotifier.value = await tripPlatform.getWakeWordStatus();
    } on MissingPluginException {
      return;
    } on PlatformException {
      return;
    }
    await refreshWakeWordTelemetry();
  }

  Future<void> refreshWakeWordTelemetry() async {
    final tripPlatform = platform;
    if (tripPlatform == null) return;
    try {
      final events = await tripPlatform.getWakeWordTelemetry();
      wakeWordTelemetryNotifier.value = events.take(NativeConfig.WAKE_TELEMETRY_MAX_EVENTS).toList();
    } on MissingPluginException {
      return;
    } on PlatformException {
      return;
    }
  }

  Future<void> clearWakeWordTelemetry() async {
    wakeWordTelemetryNotifier.value = const [];
    final tripPlatform = platform;
    if (tripPlatform == null) return;
    try {
      await tripPlatform.clearWakeWordTelemetry();
    } on MissingPluginException {
      return;
    } on PlatformException {
      return;
    }
  }

  bool get demoAllowed => demoModeAllowed(releaseOverride: releaseOverride);

  bool get tagDemoEnabled => demoAllowed && tagDemoEnabledNotifier.value;

  bool get anyDemoActive => demoAllowed && (modeInfo.isDemo || tagDemoEnabled);

  bool get cloudOnlyVoiceTest => demoAllowed && cloudOnlyVoiceTestNotifier.value;

  DemoScenario? get effectiveDemoScenario => tagDemoEnabled ? activeDemoScenario.value : null;

  @visibleForTesting
  static bool restoredTagDemoEnabled(String? stored, {required bool demoAllowed}) =>
      demoAllowed && stored == 'true';

  Future<bool> setCloudOnlyVoiceTest(bool enabled) async {
    await attach();
    if (enabled && !demoAllowed) {
      cloudOnlyVoiceTestNotifier.value = false;
      controller?.cloudOnlyVoiceTest = false;
      return false;
    }
    _prefs?.putString(cloudOnlyVoicePrefKey, enabled ? 'true' : 'false');
    cloudOnlyVoiceTestNotifier.value = enabled;
    controller?.cloudOnlyVoiceTest = enabled;
    return true;
  }

  Future<bool> setTagDemoEnabled(bool enabled) async {
    await attach();
    if (enabled && !demoAllowed) {
      tagDemoEnabledNotifier.value = false;
      _tagDemoFetchSeq += 1;
      activeDemoScenario.value = null;
      return false;
    }
    _prefs?.putString(tagDemoPrefKey, enabled ? 'true' : 'false');
    tagDemoEnabledNotifier.value = enabled;
    if (!enabled) {
      _tagDemoFetchSeq += 1;
      activeDemoScenario.value = null;
      return true;
    }
    await _refreshDemoScenario();
    return true;
  }

  Future<void> _refreshDemoScenario() async {
    final seq = ++_tagDemoFetchSeq;
    activeDemoScenario.value ??= DemoScenario.builtinFallback();
    final fetched = await demoScenarioService.fetchScenario(
      baseUrl: _baseUrl,
      apiKey: _apiKey,
    );
    if (seq == _tagDemoFetchSeq && tagDemoEnabled) {
      activeDemoScenario.value = fetched;
    }
  }

  AppModeInfo get modeInfo {
    final demo = _mode == AppRunMode.demo;
    return AppModeInfo(
      mode: _mode,
      liveApi: !demo && _configUseRealApi,
      // r9：DEMO 都用真 Google 地圖／導航（build 有開真導航時），只係定位同數據係模擬。
      realNavigation: _configUseRealNav,
      demoAllowed: demoAllowed,
    );
  }

  /// 有行程（session／FGS 啟動中）唔准切；release 唔准 DEMO。成功先重建 transport／nav／controller。
  Future<bool> setMode(AppRunMode next) async {
    await attach();
    if (next == _mode) return true;
    if (next == AppRunMode.demo && !demoAllowed) return false;
    final current = controller;
    if (current != null &&
        (current.sessionId != null ||
            current.tsm.fgsStartAccepted ||
            current.tsm.fgsRunning)) {
      return false;
    }
    _mode = next;
    _prefs?.putString(modePrefKey, next.wire);
    _demoSub?.cancel();
    demoPlayer?.stop();
    current?.dispose();
    _buildController();
    generation.value += 1;
    return true;
  }

  Future<void> _attach() async {
    final tripPlatform = ChannelTripPlatform(
      MethodChannel(ChannelTripPlatform.name),
    );
    final config = await tripPlatform.transportConfig();
    final prefs = ChannelPrefsPort(
      onWrite: (key, value) {
        if (value == null) {
          tripPlatform.prefsRemove(key);
        } else {
          tripPlatform.prefsPut(key, value);
        }
      },
    );
    final tripStore = TodayTripStore(
      prefs,
      nowMs: () => DateTime.now().millisecondsSinceEpoch,
    );
    final seed = await tripPlatform.prefsLoad();
    prefs.hydrate(seed);
    tripStore.reloadFromPrefs();
    final rawBase = config['baseUrl'];
    _baseUrl = rawBase is String ? rawBase : '';
    final rawKey = config['apiKey'];
    _apiKey = rawKey is String ? rawKey : '';
    _configUseRealApi = config['useRealApi'] == true;
    _configUseRealNav = config['useRealNavigation'] == true;
    _configUseSimLocation = config['useSimLocation'] == true;
    _mode = restoredMode(
      prefs.getString(modePrefKey),
      demoAllowed: demoAllowed,
    );
    final restoredTagDemo = restoredTagDemoEnabled(
      prefs.getString(tagDemoPrefKey),
      demoAllowed: demoAllowed,
    );
    tagDemoEnabledNotifier.value = restoredTagDemo;
    if (!restoredTagDemo) {
      _tagDemoFetchSeq += 1;
      activeDemoScenario.value = null;
    }
    cloudOnlyVoiceTestNotifier.value =
        demoAllowed && prefs.getString(cloudOnlyVoicePrefKey) == 'true';
    final storedPreference = prefs.getString(preferencePrefKey);
    if (storedPreference != null) {
      try {
        _preferenceCode = DriverPreference.fromWire(storedPreference).code;
      } on ArgumentError {
        _preferenceCode = DriverPreference.defaultPreference.code;
      }
    }
    preferences.preference = DriverPreference.fromWire(_preferenceCode);
    final storedHotword = prefs.getString(hotwordPrefKey);
    _hotwordEnabled = storedHotword == null ? DriverPreference.defaultHotwordEnabled : storedHotword != 'false';
    preferences.hotwordEnabled = _hotwordEnabled;
    final storedWakeMode = WakeWordEngineMode.fromWire(prefs.getString(wakeWordModePrefKey));
    final effectiveWakeMode = _hotwordEnabled ? storedWakeMode : WakeWordEngineMode.offTapToTalk;
    preferences.wakeWordMode = effectiveWakeMode;
    wakeWordModeNotifier.value = effectiveWakeMode;
    tripPlatform.onWakeWordStatusChanged = (status) {
      wakeWordStatusNotifier.value = status;
    };
    tripPlatform.onWakeWordTelemetry = (entry) {
      final next = [entry, ...wakeWordTelemetryNotifier.value];
      wakeWordTelemetryNotifier.value = next.take(NativeConfig.WAKE_TELEMETRY_MAX_EVENTS).toList();
    };
    _resolver = await loadPoiResolver();
    utilityStore.attachPrefs(prefs);
    scoringConfigSync.attachPrefs(prefs);
    _prefs = prefs;
    platform = tripPlatform;
    store = tripStore;
    _buildController();
    unawaited(refreshWakeWordState());
    unawaited(utilityStore.loadManifest());
    unawaited(utilityStore.checkManifestUpdateInBackground());
    unawaited(_syncScoringConfigInBackground());
    if (tagDemoEnabled) {
      unawaited(_refreshDemoScenario());
    }
  }

  Future<void> _syncScoringConfigInBackground({String? sessionId}) async {
    if (!modeInfo.liveApi) return;
    final result = await scoringConfigSync.syncConfig(
      baseUrl: _baseUrl,
      apiKey: _apiKey,
      sessionId: sessionId,
      perkMode: _preferenceCode,
      isOnline: controller?.network.isOnline() ?? true,
    );
    if (sessionId != null && result.updated && controller?.sessionId == sessionId) {
      controller?.applySyncedScoringMetadata(result.config);
    }
  }

  /// 載入本機 POI 字典樹同 STT 錯字表；錯字表讀寫失敗時安全退回空表，唔阻礙啟動。
  @visibleForTesting
  static Future<PoiNameResolver?> loadPoiResolver({
    Future<String> Function(String key)? loadAsset,
  }) async {
    final loader = loadAsset ?? rootBundle.loadString;
    try {
      final rawPoi = await loader('assets/poi/hk_poi_master.json');
      final trie = LocalPoiTrie.fromJsonString(rawPoi);
      var typo = SttTypoCorpus(const {});
      try {
        final rawTypo = await loader('assets/poi/stt_typo_corpus.json');
        typo = SttTypoCorpus.fromJsonString(rawTypo);
      } catch (_) {
        typo = SttTypoCorpus(const {});
      }
      return PoiNameResolver(trie: trie, typo: typo);
    } catch (_) {
      return null;
    }
  }

  void _buildController() {
    final tripPlatform = platform!;
    final tripStore = store!;
    final info = modeInfo;
    final engine = engineFor(info, simLocationConfig: _configUseSimLocation);
    final allowCleartext = _baseUrl.trim().toLowerCase().startsWith('http://');
    final transport = info.liveApi
        ? HttpApiTransport(
            baseUrl: _baseUrl,
            apiKey: _apiKey,
            allowLocalCleartext: allowCleartext,
          )
        : ChannelFixtureTransport(tripPlatform.fixturePost);
    final api = ApiClient(transport);
    final demoReportVerdict = ApiEndpointPolicy.check(_baseUrl, _apiKey, allowCleartext);
    final demoReportClient = demoReportVerdict.usable
        ? ApiClient(
            HttpApiTransport(
              baseUrl: _baseUrl,
              apiKey: _apiKey,
              allowLocalCleartext: allowCleartext,
            ),
          )
        : api;
    final network = TripNetwork(true);
    final tripSync = TodayTripSync(
      tripStore,
      ApiClientSyncApi(api, demoReportClient: demoReportClient),
      network,
      nowMs: () => DateTime.now().millisecondsSinceEpoch,
      isDemoReportMode: () => anyDemoActive,
      demoScenarioId: () => activeDemoScenario.value?.scenarioId ?? AppConfig.defaultDemoScenarioId,
    );
    final tripController = TripController(
      platform: tripPlatform,
      api: api,
      store: tripStore,
      sync: tripSync,
      nowMs: () => DateTime.now().millisecondsSinceEpoch,
      delay: (ms) => Future<void>.delayed(Duration(milliseconds: ms)),
      network: network,
      resolver: _resolver,
      navEngine: engine,
      scoringConfigSync: scoringConfigSync,
      onSessionStarted: (sessionId) => unawaited(_syncScoringConfigInBackground(sessionId: sessionId)),
      utilityStore: utilityStore,
      cloudOnlyVoiceTest: cloudOnlyVoiceTest,
    );
    tripController.preferenceCode = _preferenceCode;
    tripController.isolateDemonstrationSupply = info.liveApi;
    navEngine = engine;
    tripPlatform.bind(tripController);
    _wireDemo(tripController, info.isDemo);
    controller = tripController;
    sync = tripSync;
  }

  /// r9：DEMO 固定行程重播（只喺 DEMO 模式）。
  DemoTripPlayer? demoPlayer;
  StreamSubscription<TripSnapshot>? _demoSub;
  Object _demoToken = Object();

  void _wireDemo(TripController c, bool demo) {
    _demoSub?.cancel();
    _demoSub = null;
    demoPlayer?.stop();
    demoPlayer = null;
    // 令已排程、但屬於上一個 controller 嘅回呼失效。
    _demoToken = Object();
    c.deviceFixesEnabled = true;
    if (!demo) return;
    final player = DemoTripPlayer(c);
    demoPlayer = player;
    final token = _demoToken;
    _demoSub = listenForDemoPlayback(
      c,
      player,
      stillCurrent: () => identical(_demoToken, token),
    );
  }

  /// FGS 開波嗰下 `changes` 係同步廣播。若果監聽器入面即刻 `lockDestinationAt`，
  /// 會喺同一個 `_emit` 再 `_emit`，廣播流直接拋 `Cannot fire new event`，
  /// 導航目的地同重播計時器都去唔到。等呢個事件派完先同步。
  @visibleForTesting
  static StreamSubscription<TripSnapshot> listenForDemoPlayback(
    TripController c,
    DemoTripPlayer player, {
    bool Function()? stillCurrent,
  }) {
    var scheduled = false;
    return c.changes.listen((_) {
      if (scheduled) return;
      scheduled = true;
      scheduleMicrotask(() {
        scheduled = false;
        if (stillCurrent != null && !stillCurrent()) return;
        syncDemoPlayer(c, player);
      });
    });
  }

  /// prefs 讀返嚟嘅模式。release 唔准 DEMO，退回正常。
  @visibleForTesting
  static AppRunMode restoredMode(String? stored, {required bool demoAllowed}) {
    final mode = AppRunMode.fromWire(stored);
    if (mode == AppRunMode.demo && !demoAllowed) return AppRunMode.normal;
    return mode;
  }

  /// 行程開始 → 由起點播；行程結束／取消 → 停播＋重設＋還原裝置 GPS 入口。
  static void syncDemoPlayer(TripController c, DemoTripPlayer player) {
    final inTrip = c.sessionId != null && c.tsm.fgsRunning;
    if (inTrip && !player.running) {
      player.start();
    } else if (!inTrip && player.running) {
      player.stop();
      c.deviceFixesEnabled = true;
    }
  }

  /// r9：導航引擎選擇。真導航 build：正常＝真 GPS（唔推 simulator）；DEMO＝真地圖＋simulator 重播。
  @visibleForTesting
  static NavEngine engineFor(
    AppModeInfo info, {
    required bool simLocationConfig,
  }) {
    if (!info.realNavigation) return FakeNavEngine();
    return GoogleNavEngine(
      simulateUserLocation: info.isDemo || simLocationConfig,
    );
  }
}
