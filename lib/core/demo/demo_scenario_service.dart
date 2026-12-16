import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import '../constants/app_config.dart';
import '../constants/native_config.dart';
import '../net/api_client.dart';
import '../net/api_endpoint_policy.dart';

typedef DemoScenarioFetcher =
    Future<({int statusCode, String body})?> Function(
      Uri uri,
      Map<String, String> headers,
      int timeoutMs,
    );

/// 3 級示範停車場標籤（對應後端 `demo_scenarios`）。
class DemoTag {
  const DemoTag({
    required this.tier,
    required this.code,
    required this.label,
    required this.severity,
    required this.detail,
    this.isDemo = true,
  });

  final int tier;
  final String code;
  final String label;
  final String severity;
  final String detail;
  final bool isDemo;

  static DemoTag? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final map = Map<Object?, Object?>.from(raw);
    final rawTier = map['tier'];
    final int? tier;
    if (rawTier is int) {
      tier = rawTier;
    } else if (rawTier is num && rawTier.isFinite && rawTier % 1 == 0) {
      tier = rawTier.toInt();
    } else {
      tier = null;
    }
    if (tier == null || tier < 1 || tier > 3) return null;

    final label = (map['label'] as String?)?.trim() ?? '';
    if (label.isEmpty) return null;

    final code = (map['code'] as String?)?.trim() ?? '';
    final severity = ((map['severity'] as String?)?.trim() ?? '').toUpperCase();
    final detail = (map['detail'] as String?)?.trim() ?? label;

    return DemoTag(
      tier: tier,
      code: code.isEmpty ? 'DEMO_T$tier' : code,
      label: label,
      severity: severity.isEmpty ? _defaultSeverityForTier(tier) : severity,
      detail: detail,
      isDemo: true,
    );
  }

  static String _defaultSeverityForTier(int tier) => switch (tier) {
    1 => 'CRITICAL',
    2 => 'WARNING',
    _ => 'POSITIVE',
  };
}

/// 示範標籤情境（先查 `carparkTags[carparkId]`，搵唔到退回 `slotTags['slot_$index']`）。
class DemoScenario {
  const DemoScenario({
    required this.scenarioId,
    required this.source,
    required this.carparkTags,
    required this.slotTags,
    this.contextLabel,
    this.isDemo = true,
  });

  final String scenarioId;
  final bool isDemo;
  final String source;
  final String? contextLabel;
  final Map<String, List<DemoTag>> carparkTags;
  final Map<String, List<DemoTag>> slotTags;

  List<DemoTag> tagsForCard({required String carparkId, required int index}) {
    final byCarpark = carparkTags[carparkId];
    if (byCarpark != null && byCarpark.isNotEmpty) return byCarpark;
    final bySlot = slotTags['slot_$index'];
    if (bySlot != null && bySlot.isNotEmpty) return bySlot;
    return const <DemoTag>[];
  }

  static DemoScenario? fromJson(
    Map<String, Object?> root, {
    required String fallbackScenarioId,
  }) {
    final carparkTags = _parseTagGroup(root['carpark_tags']);
    final slotTags = _parseTagGroup(root['slot_tags']);
    if (carparkTags.isEmpty && slotTags.isEmpty) return null;

    final rawId = root['scenario_id'];
    final scenarioId =
        rawId is String && DemoScenarioService.isValidScenarioId(rawId)
        ? rawId
        : fallbackScenarioId;
    final rawSource = root['source'];
    final source = rawSource is String && rawSource.trim().isNotEmpty
        ? rawSource.trim()
        : 'firestore';
    final override = root['context_override'];
    String? contextLabel;
    if (override is Map) {
      final rawLabel = override['label'];
      if (rawLabel is String && rawLabel.trim().isNotEmpty) {
        contextLabel = rawLabel.trim();
      }
    }

    return DemoScenario(
      scenarioId: scenarioId,
      isDemo: true,
      source: source,
      contextLabel: contextLabel,
      carparkTags: carparkTags,
      slotTags: slotTags,
    );
  }

  static Map<String, List<DemoTag>> _parseTagGroup(Object? raw) {
    if (raw is! Map) return const <String, List<DemoTag>>{};
    final out = <String, List<DemoTag>>{};
    for (final entry in raw.entries) {
      final key = entry.key;
      final value = entry.value;
      if (key is! String || key.trim().isEmpty || value is! List) continue;
      final tags = <DemoTag>[];
      for (final item in value) {
        final parsed = DemoTag.fromJson(item);
        if (parsed != null) tags.add(parsed);
      }
      if (tags.isNotEmpty) {
        out[key] = List<DemoTag>.unmodifiable(tags);
      }
    }
    return Map<String, List<DemoTag>>.unmodifiable(out);
  }

  /// 對齊 `server/app/demo.py` 嘅內建 3 級示範保底標籤。
  static DemoScenario builtinFallback({
    String scenarioId = AppConfig.defaultDemoScenarioId,
  }) {
    final cleanId = DemoScenarioService.isValidScenarioId(scenarioId)
        ? scenarioId
        : AppConfig.defaultDemoScenarioId;
    return DemoScenario(
      scenarioId: cleanId,
      isDemo: true,
      source: 'local_fallback',
      contextLabel: '示範情境：雨天假日',
      carparkTags: const <String, List<DemoTag>>{
        'CP_LANGHAM': [
          DemoTag(
            tier: 1,
            code: 'DEMO_ENTRANCE_QUEUE',
            label: '入口排長龍',
            severity: 'CRITICAL',
            detail: '示範即時警告：近 15 分鐘上海街入口車龍延伸，建議預留排隊時間。',
          ),
          DemoTag(
            tier: 2,
            code: 'TIGHT_BAYS',
            label: '柱位偏窄',
            severity: 'WARNING',
            detail: '示範場地特徵：部分轉角柱位較窄，七人車泊位時請留意兩側距離。',
          ),
          DemoTag(
            tier: 3,
            code: 'DEMO_FREE_PARKING_2H',
            label: '消費免費泊車2小時',
            severity: 'POSITIVE',
            detail: '示範優惠／設施：同日場內電子消費滿指定金額可享 2 小時免費泊車。',
          ),
        ],
      },
      slotTags: const <String, List<DemoTag>>{
        'slot_0': [
          DemoTag(
            tier: 1,
            code: 'DEMO_ENTRANCE_QUEUE',
            label: '入口排長龍',
            severity: 'CRITICAL',
            detail: '示範即時警告：首選停車場入口現時排隊緩慢。',
          ),
          DemoTag(
            tier: 2,
            code: 'TIGHT_BAYS',
            label: '柱位偏窄',
            severity: 'WARNING',
            detail: '示範場地特徵：場內柱位距離較緊，大車須留神。',
          ),
          DemoTag(
            tier: 3,
            code: 'DEMO_FREE_PARKING_2H',
            label: '消費免費泊車2小時',
            severity: 'POSITIVE',
            detail: '示範優惠／設施：憑場內商戶消費單據享 2 小時免費泊車。',
          ),
        ],
        'slot_1': [
          DemoTag(
            tier: 1,
            code: 'DEMO_LANE_CONGESTION',
            label: '通道擠塞',
            severity: 'CRITICAL',
            detail: '示範即時警告：對開支路車流擠塞，入場時間或略增。',
          ),
          DemoTag(
            tier: 2,
            code: 'STEEP_OR_NARROW_RAMP',
            label: '斜路急彎',
            severity: 'WARNING',
            detail: '示範場地特徵：地庫落斜彎位較急，低底盤車輛請慢駛。',
          ),
          DemoTag(
            tier: 3,
            code: 'DEMO_EV_CHARGER_PLENTY',
            label: 'EV充電位充足',
            severity: 'POSITIVE',
            detail: '示範優惠／設施：場內設有多個中速及快速電動車充電位。',
          ),
        ],
        'slot_2': [
          DemoTag(
            tier: 1,
            code: 'DEMO_SUSPECTED_BLOCKED',
            label: '疑似霸位',
            severity: 'CRITICAL',
            detail: '示範即時警告：近期有司機回報部分車位疑被臨時雪糕筒佔用。',
          ),
          DemoTag(
            tier: 2,
            code: 'LOW_HEIGHT_LIMIT',
            label: '限高較低',
            severity: 'WARNING',
            detail: '示範場地特徵：場內淨高約 1.9 米，高身客貨車入場前請先確認。',
          ),
          DemoTag(
            tier: 3,
            code: 'DEMO_NIGHT_DISCOUNT',
            label: '夜泊優惠時段',
            severity: 'POSITIVE',
            detail: '示範優惠／設施：晚上 10 時後入場可享夜泊優惠收費。',
          ),
        ],
      },
    );
  }
}

/// 輕量雲端讀取層：拉取 `GET /v1/demo/scenarios?scenario_id=...`，離線或失敗時自動退回本地 3 級保底。
class DemoScenarioService {
  DemoScenarioService({
    DemoScenarioFetcher? fetcher,
    this.timeoutMs = NativeConfig.API_TIMEOUT_MS,
  }) : _fetcher = fetcher ?? _defaultHttpGet;

  final DemoScenarioFetcher _fetcher;
  final int timeoutMs;

  static final RegExp _scenarioIdPattern = RegExp(
    r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$',
  );

  static bool isValidScenarioId(String value) {
    if (value.isEmpty || value.contains('/') || value.contains('..')) {
      return false;
    }
    return _scenarioIdPattern.hasMatch(value);
  }

  Future<DemoScenario> fetchScenario({
    required String baseUrl,
    required String apiKey,
    String scenarioId = AppConfig.defaultDemoScenarioId,
  }) async {
    final cleanId = isValidScenarioId(scenarioId)
        ? scenarioId
        : AppConfig.defaultDemoScenarioId;
    final allowLocalCleartext = baseUrl.trim().toLowerCase().startsWith(
      'http://',
    );
    final verdict = ApiEndpointPolicy.check(
      baseUrl,
      apiKey,
      allowLocalCleartext,
    );
    if (!verdict.usable) {
      return DemoScenario.builtinFallback(scenarioId: cleanId);
    }
    final joined = ApiEndpointPolicy.joinUrl(
      verdict.normalizedBaseUrl,
      ApiClient.DEMO_SCENARIOS,
      allowLocalCleartext,
    );
    if (joined == null) {
      return DemoScenario.builtinFallback(scenarioId: cleanId);
    }
    final uri = Uri.parse(
      joined,
    ).replace(queryParameters: <String, String>{'scenario_id': cleanId});
    final headers = <String, String>{
      ApiClient.HEADER_API_KEY: apiKey,
      HttpHeaders.acceptHeader: ApiClient.JSON_CONTENT_TYPE,
    };
    try {
      final response = await _fetcher(uri, headers, timeoutMs);
      if (response == null ||
          response.statusCode < 200 ||
          response.statusCode > 299) {
        return DemoScenario.builtinFallback(scenarioId: cleanId);
      }
      final decoded = jsonDecode(response.body);
      if (decoded is! Map) {
        return DemoScenario.builtinFallback(scenarioId: cleanId);
      }
      final parsed = DemoScenario.fromJson(
        Map<String, Object?>.from(decoded),
        fallbackScenarioId: cleanId,
      );
      return parsed ?? DemoScenario.builtinFallback(scenarioId: cleanId);
    } catch (_) {
      return DemoScenario.builtinFallback(scenarioId: cleanId);
    }
  }

  static Future<({int statusCode, String body})?> _defaultHttpGet(
    Uri uri,
    Map<String, String> headers,
    int timeoutMs,
  ) async {
    final client = HttpClient();
    try {
      Future<({int statusCode, String body})?> send() async {
        final request = await client.getUrl(uri);
        request.followRedirects = false;
        headers.forEach(request.headers.set);
        final response = await request.close();
        final bytes = await _readCapped(response);
        if (bytes == null) return null;
        return (statusCode: response.statusCode, body: utf8.decode(bytes));
      }

      return await send().timeout(
        Duration(milliseconds: timeoutMs),
        onTimeout: () {
          client.close(force: true);
          return null;
        },
      );
    } catch (_) {
      return null;
    } finally {
      client.close(force: true);
    }
  }

  static Future<List<int>?> _readCapped(HttpClientResponse response) {
    final completer = Completer<List<int>?>();
    final out = BytesBuilder(copy: false);
    var total = 0;
    late final StreamSubscription<List<int>> sub;
    sub = response.listen(
      (chunk) {
        total += chunk.length;
        if (total > NativeConfig.MAX_RESPONSE_BYTES) {
          sub.cancel();
          if (!completer.isCompleted) completer.complete(null);
          return;
        }
        out.add(chunk);
      },
      onDone: () {
        if (!completer.isCompleted) completer.complete(out.takeBytes());
      },
      onError: (Object error, StackTrace stack) {
        if (!completer.isCompleted) completer.complete(null);
      },
      cancelOnError: true,
    );
    return completer.future;
  }
}
