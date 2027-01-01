import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart';

import '../constants/native_config.dart';
import '../net/api_client.dart';
import '../net/api_endpoint_policy.dart';
import '../trip/prefs_port.dart';
import 'scoring_config.dart';

typedef ScoringConfigFetcher = Future<({int statusCode, String body})?> Function(
  Uri uri,
  Map<String, String> headers,
  int timeoutMs,
);

enum ScoringConfigSource { builtinDefault, localCache, remote }

class ScoringConfigSyncResult {
  const ScoringConfigSyncResult({
    required this.config,
    required this.updated,
    required this.source,
    this.skippedReason,
  });

  final ScoringConfig config;
  final bool updated;
  final ScoringConfigSource source;
  final String? skippedReason;
}

/// Non-blocking remote synchronization service for `GET /v1/scoring/config`.
///
/// Hydrates synchronously from [PrefsPort] on construction (or [attachPrefs])
/// and falls back silently to the cached or built-in [ScoringConfig] when
/// offline, timed out, or receiving invalid data.
class ScoringConfigSyncService {
  ScoringConfigSyncService({
    this._prefs,
    ScoringConfigFetcher? fetcher,
    this.timeoutMs = defaultTimeoutMs,
    ScoringConfig fallbackConfig = const ScoringConfig(),
    DateTime Function()? nowUtc,
  })  : _fetcher = fetcher ?? _defaultHttpGet,
        _fallbackConfig = fallbackConfig,
        _nowUtc = nowUtc ?? (() => DateTime.now().toUtc()),
        configNotifier = ValueNotifier<ScoringConfig>(fallbackConfig) {
    _hydrateFromCache();
  }

  static const String cachePrefKey = 'hkp_scoring_config_cache_v1';
  static const int defaultTimeoutMs = NativeConfig.API_TIMEOUT_MS;

  final ScoringConfigFetcher _fetcher;
  final int timeoutMs;
  final ScoringConfig _fallbackConfig;
  final DateTime Function() _nowUtc;
  final ValueNotifier<ScoringConfig> configNotifier;

  PrefsPort? _prefs;
  ScoringConfigSource _currentSource = ScoringConfigSource.builtinDefault;
  DateTime? _lastSyncedAtUtc;
  int _syncSeq = 0;

  ScoringConfig get currentConfig => configNotifier.value;
  ScoringConfigSource get currentSource => _currentSource;
  DateTime? get lastSyncedAtUtc => _lastSyncedAtUtc;

  void attachPrefs(PrefsPort prefs) {
    _prefs = prefs;
    if (_currentSource != ScoringConfigSource.remote) {
      _hydrateFromCache();
    }
  }

  void _hydrateFromCache() {
    final raw = _prefs?.getString(cachePrefKey);
    if (raw == null || raw.trim().isEmpty) {
      if (_currentSource == ScoringConfigSource.builtinDefault) {
        configNotifier.value = _fallbackConfig;
      }
      return;
    }
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map) return;
      final map = Map<String, dynamic>.from(decoded);
      if (!_hasUsablePayload(map)) return;
      configNotifier.value = ScoringConfig.fromCacheJson(map);
      _currentSource = ScoringConfigSource.localCache;
    } catch (_) {
      // Keep fallback config when cache is unreadable or corrupted.
    }
  }

  static bool _hasUsablePayload(Map<String, dynamic> decoded) {
    if (decoded['weights'] is Map) return true;
    final version = decoded['config_version'];
    return version is String && version.trim().isNotEmpty;
  }

  /// Triggers a fire-and-forget remote sync without blocking the caller.
  void syncInBackground({
    required String baseUrl,
    required String apiKey,
    String? sessionId,
    String? district,
    String? gridId,
    String? weatherTag,
    String? perkMode,
    bool isOnline = true,
  }) {
    unawaited(
      syncConfig(
        baseUrl: baseUrl,
        apiKey: apiKey,
        sessionId: sessionId,
        district: district,
        gridId: gridId,
        weatherTag: weatherTag,
        perkMode: perkMode,
        isOnline: isOnline,
      ),
    );
  }

  /// Fetches `GET /v1/scoring/config`, updates [configNotifier], and persists
  /// to local cache on success. Never throws; silently preserves the existing
  /// cached or default config on any error or timeout.
  Future<ScoringConfigSyncResult> syncConfig({
    required String baseUrl,
    required String apiKey,
    String? sessionId,
    String? district,
    String? gridId,
    String? weatherTag,
    String? perkMode,
    bool isOnline = true,
  }) async {
    if (!isOnline) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'offline',
      );
    }

    final allowLocalCleartext =
        baseUrl.trim().toLowerCase().startsWith('http://');
    final verdict =
        ApiEndpointPolicy.check(baseUrl, apiKey, allowLocalCleartext);
    if (!verdict.usable) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'unusable_endpoint',
      );
    }

    final joined = ApiEndpointPolicy.joinUrl(
      verdict.normalizedBaseUrl,
      ApiClient.SCORING_CONFIG,
      allowLocalCleartext,
    );
    if (joined == null) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'unusable_endpoint',
      );
    }

    final query = <String, String>{};
    void putIfNonBlank(String key, String? value) {
      final trimmed = value?.trim();
      if (trimmed != null && trimmed.isNotEmpty) {
        query[key] = trimmed;
      }
    }

    putIfNonBlank('session_id', sessionId);
    putIfNonBlank('district', district);
    putIfNonBlank('grid_id', gridId);
    putIfNonBlank('weather_tag', weatherTag);
    putIfNonBlank('perk_mode', perkMode);

    final uri = query.isEmpty
        ? Uri.parse(joined)
        : Uri.parse(joined).replace(queryParameters: query);

    final headers = <String, String>{
      ApiClient.HEADER_API_KEY: apiKey,
      HttpHeaders.acceptHeader: ApiClient.JSON_CONTENT_TYPE,
    };

    final seq = ++_syncSeq;
    ({int statusCode, String body})? response;
    try {
      final Future<({int statusCode, String body})?> call = _fetcher(
        uri,
        headers,
        timeoutMs,
      ).then<({int statusCode, String body})?>((value) => value);
      response = await call.timeout(
        Duration(milliseconds: timeoutMs),
        onTimeout: () => null,
      );
    } on TimeoutException {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'timeout',
      );
    } catch (_) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'fetch_error',
      );
    }

    if (response == null) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'timeout_or_empty',
      );
    }
    if (response.statusCode < 200 || response.statusCode > 299) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'http_${response.statusCode}',
      );
    }

    final Map<String, dynamic> decoded;
    try {
      final raw = jsonDecode(response.body);
      if (raw is! Map) {
        return ScoringConfigSyncResult(
          config: currentConfig,
          updated: false,
          source: _currentSource,
          skippedReason: 'invalid_json',
        );
      }
      decoded = Map<String, dynamic>.from(raw);
    } catch (_) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'invalid_json',
      );
    }

    if (!_hasUsablePayload(decoded)) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'empty_payload',
      );
    }

    if (seq != _syncSeq) {
      return ScoringConfigSyncResult(
        config: currentConfig,
        updated: false,
        source: _currentSource,
        skippedReason: 'superseded',
      );
    }

    final parsed = ScoringConfig.fromRemoteJson(decoded);
    configNotifier.value = parsed;
    _currentSource = ScoringConfigSource.remote;
    _lastSyncedAtUtc = _nowUtc();
    try {
      _prefs?.putString(cachePrefKey, jsonEncode(parsed.toCacheJson()));
    } catch (_) {
      // Cache write failures never interrupt runtime scoring.
    }

    return ScoringConfigSyncResult(
      config: parsed,
      updated: true,
      source: _currentSource,
    );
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
