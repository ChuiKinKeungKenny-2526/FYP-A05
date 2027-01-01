import 'dart:convert';
import 'dart:io';

import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/scoring/scoring_config.dart';
import 'package:copilot/core/scoring/scoring_config_sync_service.dart';
import 'package:copilot/core/trip/prefs_port.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('ScoringConfigSyncService', () {
    test('cold start hydrates synchronously from local cache and falls back on empty/corrupt cache', () {
      final prefs = MemoryPrefsPort();
      final emptyService = ScoringConfigSyncService(prefs: prefs);
      expect(emptyService.currentSource, ScoringConfigSource.builtinDefault);
      expect(emptyService.currentConfig.configVersion, 'default');

      const cached = ScoringConfig(
        wDist: 64.0,
        dMaxMeters: 1650.0,
        configVersion: 'v3',
        experimentArm: 'canary',
        appliedOverlays: ['mk'],
      );
      prefs.putString(
        ScoringConfigSyncService.cachePrefKey,
        jsonEncode(cached.toCacheJson()),
      );

      final hydrated = ScoringConfigSyncService(prefs: prefs);
      expect(hydrated.currentSource, ScoringConfigSource.localCache);
      expect(hydrated.currentConfig.configVersion, 'v3');
      expect(hydrated.currentConfig.experimentArm, 'canary');
      expect(hydrated.currentConfig.wDist, 64.0);
      expect(hydrated.currentConfig.dMaxMeters, 1650.0);
      expect(hydrated.currentConfig.appliedOverlays, ['mk']);

      prefs.putString(ScoringConfigSyncService.cachePrefKey, '{not-json');
      final corrupt = ScoringConfigSyncService(prefs: prefs);
      expect(corrupt.currentSource, ScoringConfigSource.builtinDefault);
      expect(corrupt.currentConfig.configVersion, 'default');
    });

    test('fetches GET /v1/scoring/config with query params and API key, updates notifier, and persists cache', () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => server.close(force: true));

      Uri? seenUri;
      String? seenKey;
      server.listen((request) async {
        seenUri = request.requestedUri;
        seenKey = request.headers.value(ApiClient.HEADER_API_KEY);
        request.response.statusCode = 200;
        request.response.write(
          jsonEncode({
            'config_version': 'v8',
            'experiment_arm': 'canary',
            'applied_overlays': ['district:yau_tsim_mong', 'weather:rain'],
            'weights': {
              'w_dist': 58.0,
              'w_vac': 42.0,
              'd_max_meters': 1900.0,
              'detour_penalty_per_minute': 6.0,
            },
          }),
        );
        await request.response.close();
      });

      final prefs = MemoryPrefsPort();
      final fixedNow = DateTime.utc(2027, 1, 2, 0, 0, 0);
      final service = ScoringConfigSyncService(
        prefs: prefs,
        timeoutMs: 2000,
        nowUtc: () => fixedNow,
      );

      final result = await service.syncConfig(
        baseUrl: 'http://127.0.0.1:${server.port}',
        apiKey: 'secret-key',
        sessionId: 'sess-123',
        district: 'YAU_TSIM_MONG',
        weatherTag: 'rain',
        perkMode: 'SMART_HYBRID',
      );

      expect(seenUri?.path, ApiClient.SCORING_CONFIG);
      expect(seenUri?.queryParameters, {
        'session_id': 'sess-123',
        'district': 'YAU_TSIM_MONG',
        'weather_tag': 'rain',
        'perk_mode': 'SMART_HYBRID',
      });
      expect(seenKey, 'secret-key');

      expect(result.updated, isTrue);
      expect(result.source, ScoringConfigSource.remote);
      expect(service.currentConfig.configVersion, 'v8');
      expect(service.currentConfig.experimentArm, 'canary');
      expect(service.currentConfig.wDist, 58.0);
      expect(service.currentConfig.wVac, 42.0);
      expect(service.currentConfig.dMaxMeters, 1900.0);
      expect(service.currentConfig.detourPenaltyPerMinute, 6.0);
      expect(service.lastSyncedAtUtc, fixedNow);

      // Verify persisted to local cache for next cold start.
      final restarted = ScoringConfigSyncService(prefs: prefs);
      expect(restarted.currentSource, ScoringConfigSource.localCache);
      expect(restarted.currentConfig.configVersion, 'v8');
      expect(restarted.currentConfig.experimentArm, 'canary');
      expect(restarted.currentConfig.appliedOverlays, ['district:yau_tsim_mong', 'weather:rain']);
    });

    test('offline, timeout, HTTP 500, exception, empty JSON, and bad JSON preserve previous cache', () async {
      final prefs = MemoryPrefsPort();
      const cached = ScoringConfig(
        wDist: 61.0,
        configVersion: 'v5',
        experimentArm: 'active',
      );
      prefs.putString(
        ScoringConfigSyncService.cachePrefKey,
        jsonEncode(cached.toCacheJson()),
      );

      final offline = await ScoringConfigSyncService(
        prefs: prefs,
        fetcher: (uri, headers, timeoutMs) async => fail('should not fetch when offline'),
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k', isOnline: false);
      expect(offline.updated, isFalse);
      expect(offline.skippedReason, 'offline');
      expect(offline.config.configVersion, 'v5');
      expect(offline.config.wDist, 61.0);

      final timedOut = await ScoringConfigSyncService(
        prefs: prefs,
        timeoutMs: 30,
        fetcher: (uri, headers, timeoutMs) async {
          await Future<void>.delayed(const Duration(milliseconds: 200));
          return (statusCode: 200, body: '{"config_version":"v99","weights":{"w_dist":99}}');
        },
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(timedOut.updated, isFalse);
      expect(timedOut.config.configVersion, 'v5');
      expect(timedOut.config.wDist, 61.0);

      final http500 = await ScoringConfigSyncService(
        prefs: prefs,
        fetcher: (uri, headers, timeoutMs) async => (statusCode: 500, body: '{}'),
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(http500.updated, isFalse);
      expect(http500.skippedReason, 'http_500');
      expect(http500.config.configVersion, 'v5');

      final threw = await ScoringConfigSyncService(
        prefs: prefs,
        fetcher: (uri, headers, timeoutMs) async => throw const SocketException('offline'),
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(threw.updated, isFalse);
      expect(threw.skippedReason, 'fetch_error');
      expect(threw.config.configVersion, 'v5');

      final emptyObj = await ScoringConfigSyncService(
        prefs: prefs,
        fetcher: (uri, headers, timeoutMs) async => (statusCode: 200, body: '{}'),
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(emptyObj.updated, isFalse);
      expect(emptyObj.skippedReason, 'empty_payload');
      expect(emptyObj.config.configVersion, 'v5');

      final badJson = await ScoringConfigSyncService(
        prefs: prefs,
        fetcher: (uri, headers, timeoutMs) async => (statusCode: 200, body: 'not-json'),
      ).syncConfig(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(badJson.updated, isFalse);
      expect(badJson.skippedReason, 'invalid_json');
      expect(badJson.config.configVersion, 'v5');
    });

    test('falls back to built-in default when no cache exists and endpoint is unusable', () async {
      final service = ScoringConfigSyncService(prefs: MemoryPrefsPort());
      final result = await service.syncConfig(baseUrl: '', apiKey: '');
      expect(result.updated, isFalse);
      expect(result.source, ScoringConfigSource.builtinDefault);
      expect(result.config.configVersion, 'default');
      expect(result.config.experimentArm, 'active');
    });
  });
}
