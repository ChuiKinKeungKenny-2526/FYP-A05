import 'dart:convert';
import 'dart:io';

import 'package:copilot/app/app_mode.dart';
import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_config.dart';
import 'package:copilot/core/demo/demo_scenario_service.dart';
import 'package:copilot/core/net/api_client.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('DemoScenarioService', () {
    test('fetches GET /v1/demo/scenarios?scenario_id=default with API key and forces isDemo=true', () async {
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
            'scenario_id': 'default',
            'source': 'firestore',
            'context_override': {'label': '示範情境：雲端測試'},
            'carpark_tags': {
              'CP_LANGHAM': [
                {
                  'tier': 1,
                  'code': 'CLOUD_T1',
                  'label': '雲端紅牌',
                  'severity': 'CRITICAL',
                  'detail': '雲端測試 Tier 1',
                  'is_demo': false,
                },
                {
                  'tier': 2,
                  'code': 'CLOUD_T2',
                  'label': '雲端黃牌',
                  'severity': 'WARNING',
                  'detail': '雲端測試 Tier 2',
                },
                {
                  'tier': 3,
                  'code': 'CLOUD_T3',
                  'label': '雲端綠牌',
                  'severity': 'POSITIVE',
                  'detail': '雲端測試 Tier 3',
                },
              ],
            },
            'slot_tags': {
              'slot_0': [
                {
                  'tier': 1,
                  'code': 'SLOT0_T1',
                  'label': '順位零紅牌',
                  'severity': 'CRITICAL',
                  'detail': '順位零示範',
                },
              ],
            },
          }),
        );
        await request.response.close();
      });

      final service = DemoScenarioService(timeoutMs: 2000);
      final scenario = await service.fetchScenario(
        baseUrl: 'http://127.0.0.1:${server.port}',
        apiKey: 'secret-demo-key',
      );

      expect(seenUri?.path, ApiClient.DEMO_SCENARIOS);
      expect(seenUri?.queryParameters['scenario_id'], AppConfig.defaultDemoScenarioId);
      expect(seenKey, 'secret-demo-key');
      expect(scenario.source, 'firestore');
      expect(scenario.contextLabel, '示範情境：雲端測試');

      final langham = scenario.tagsForCard(carparkId: 'CP_LANGHAM', index: 0);
      expect(langham.map((t) => t.label).toList(), ['雲端紅牌', '雲端黃牌', '雲端綠牌']);
      expect(langham.every((t) => t.isDemo), isTrue);

      final realFallback = scenario.tagsForCard(carparkId: 'CP_REAL_999', index: 0);
      expect(realFallback.single.label, '順位零紅牌');
    });

    test('falls back to built-in 3-tier scenario when baseUrl is blank, HTTP fails, or JSON is invalid', () async {
      final service = DemoScenarioService(
        fetcher: (uri, headers, timeoutMs) async => (statusCode: 500, body: '{"error":"down"}'),
      );

      final blankUrl = await service.fetchScenario(baseUrl: '', apiKey: 'k');
      expect(blankUrl.source, 'local_fallback');
      expect(blankUrl.tagsForCard(carparkId: 'CP_LANGHAM', index: 0), hasLength(3));
      expect(blankUrl.tagsForCard(carparkId: 'CP_REAL_A', index: 0), hasLength(3));
      expect(blankUrl.tagsForCard(carparkId: 'CP_REAL_B', index: 1), hasLength(3));
      expect(blankUrl.tagsForCard(carparkId: 'CP_REAL_C', index: 2), hasLength(3));

      final http500 = await service.fetchScenario(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(http500.source, 'local_fallback');
      expect(http500.tagsForCard(carparkId: 'CP_LANGHAM', index: 0).first.tier, 1);

      final badJsonService = DemoScenarioService(
        fetcher: (uri, headers, timeoutMs) async => (statusCode: 200, body: 'not-json'),
      );
      final badJson = await badJsonService.fetchScenario(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(badJson.source, 'local_fallback');
      expect(badJson.tagsForCard(carparkId: 'CP_REAL_X', index: 1).map((t) => t.tier).toList(), [1, 2, 3]);

      final throwingService = DemoScenarioService(
        fetcher: (uri, headers, timeoutMs) => Future<({int statusCode, String body})?>.error(Exception('offline')),
      );
      final offline = await throwingService.fetchScenario(baseUrl: 'https://api.example.hk', apiKey: 'k');
      expect(offline.source, 'local_fallback');
      expect(offline.tagsForCard(carparkId: 'CP_LANGHAM', index: 0), hasLength(3));
    });

    test('restoredTagDemoEnabled and restoredMode enforce release restrictions', () {
      expect(TripRuntime.restoredTagDemoEnabled('true', demoAllowed: true), isTrue);
      expect(TripRuntime.restoredTagDemoEnabled('false', demoAllowed: true), isFalse);
      expect(TripRuntime.restoredTagDemoEnabled(null, demoAllowed: true), isFalse);
      expect(TripRuntime.restoredTagDemoEnabled('true', demoAllowed: false), isFalse);
      expect(TripRuntime.restoredMode('DEMO', demoAllowed: false), AppRunMode.normal);
    });
  });
}
