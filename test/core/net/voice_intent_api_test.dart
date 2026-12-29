import 'dart:convert';

import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/fake_api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:copilot/core/net/voice_intent_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('VoiceIntentRequestPayload serializes exact server schema keys and omits unpaired coords', () {
    const req = VoiceIntentRequestPayload(
      sessionId: 'sess-123',
      text: '  急搵公廁  ',
      lat: 22.3234,
      lng: 114.1621,
      pendingConfirm: PendingConfirmContextPayload(
        intent: 'FIND_TOILET',
        targetName: '洋松街公廁',
        targetId: 'fehd:53',
        targetLat: 22.32343,
        targetLng: 114.16218,
        createdAt: 1000.0,
        ageSeconds: 2.5,
        ttlSeconds: 15,
      ),
    );
    final json = req.toJson();
    expect(json.keys.toSet(), {
      'session_id',
      'text',
      'lat',
      'lng',
      'speech_locale',
      'pending_confirm',
    });
    expect(json['text'], '急搵公廁');
    expect(json['speech_locale'], 'zh-HK');
    final pending = json['pending_confirm'] as Map<String, Object?>;
    expect(pending.keys.toSet(), {
      'intent',
      'target_name',
      'target_id',
      'target_lat',
      'target_lng',
      'created_at',
      'age_seconds',
      'ttl_seconds',
    });

    const unpaired = VoiceIntentRequestPayload(text: 'hi', lat: 22.3);
    expect(unpaired.hasPairedCoords, isFalse);
    expect(unpaired.toJson().containsKey('lat'), isFalse);
    expect(unpaired.toJson().containsKey('lng'), isFalse);
  });

  test('ApiClient.voiceIntent parses valid cloud response with candidate', () async {
    final body = jsonEncode({
      'intent': 'FIND_TOILET',
      'action_mode': 'DIVERSION_CONFIRM',
      'needs_confirm': true,
      'confirm_ttl_seconds': 15,
      'spoken_cue': '最近係洋松街公廁，距離約 50 米，要唔要轉過去？',
      'candidate': {
        'kind': 'toilet',
        'id': 'fehd:53',
        'name': '洋松街公廁',
        'address': '洋松街105號',
        'lat': 22.32343,
        'lng': 114.16218,
        'distance_m': 50,
        'nearest_petrol_id': 'petrol:24',
        'nearest_petrol_name': '82 Tai Kok Tsui Road Service Station',
        'nearest_petrol_m': 308,
      },
      'destination_name': null,
      'confidence': 0.96,
      'source_layer': 'gemini_flash_lite',
      'fallback_reason': null,
    });
    final transport = FakeApiTransport([HttpResult(statusCode: 200, bodyJson: body)]);
    final greyEvents = <bool>[];
    final client = ApiClient(
      transport,
      sleeper: (_) async {},
      onNetworkEffects: ({required grey, required ready}) => greyEvents.add(grey),
    );

    final res = await client.voiceIntent(
      const VoiceIntentRequestPayload(
        sessionId: 'sess-1',
        text: '急搵公廁',
        lat: 22.3234,
        lng: 114.1621,
      ),
    );
    expect(transport.calls.single.path, ApiClient.VOICE_INTENT);
    expect(res.succeeded, isTrue);
    expect(res.shouldFallbackLocally, isFalse);
    expect(res.response!.intent, 'FIND_TOILET');
    expect(res.response!.isDiversionConfirm, isTrue);
    expect(res.response!.candidate!.hasPairedPetrol, isTrue);
    expect(greyEvents, isEmpty);
  });

  test('ApiClient.voiceIntent flags fallback and NEVER triggers grey lamp on timeout/error/fallback', () async {
    final greyEvents = <bool>[];
    final transport = FakeApiTransport([
      const HttpResult(statusCode: 0, timedOut: true),
      const HttpResult(statusCode: 502, bodyJson: '{"detail":"bad gateway"}'),
      HttpResult(
        statusCode: 200,
        bodyJson: jsonEncode({
          'intent': 'UNKNOWN',
          'action_mode': 'READ_ONLY',
          'needs_confirm': false,
          'confirm_ttl_seconds': 0,
          'spoken_cue': '唔好意思，聽唔太清楚',
          'source_layer': 'fallback',
          'fallback_reason': 'cloud_timeout',
        }),
      ),
      const HttpResult(statusCode: 200, bodyJson: 'not-json'),
    ]);
    final client = ApiClient(
      transport,
      sleeper: (_) async {},
      onNetworkEffects: ({required grey, required ready}) => greyEvents.add(grey),
    );
    const req = VoiceIntentRequestPayload(text: '搵公廁', lat: 22.3, lng: 114.17);

    final r1 = await client.voiceIntent(req);
    expect(r1.succeeded, isFalse);
    expect(r1.timedOut, isTrue);
    expect(r1.shouldFallbackLocally, isTrue);

    final r2 = await client.voiceIntent(req);
    expect(r2.succeeded, isFalse);
    expect(r2.httpStatus, 502);
    expect(r2.shouldFallbackLocally, isTrue);

    final r3 = await client.voiceIntent(req);
    expect(r3.succeeded, isTrue);
    expect(r3.response!.isFallback, isTrue);
    expect(r3.shouldFallbackLocally, isTrue);

    final r4 = await client.voiceIntent(req);
    expect(r4.succeeded, isFalse);
    expect(r4.shouldFallbackLocally, isTrue);

    expect(greyEvents, isEmpty, reason: 'voiceIntent must never trigger false grey-lamp');
    expect(transport.calls, hasLength(4), reason: 'voiceIntent must do single-shot calls without 9.5s retry');
  });

  test('ApiClient.voiceIntent rejects empty input or unpaired coords without posting', () async {
    final transport = FakeApiTransport(const []);
    final client = ApiClient(transport, sleeper: (_) async {});
    final r1 = await client.voiceIntent(const VoiceIntentRequestPayload(text: '   '));
    final r2 = await client.voiceIntent(const VoiceIntentRequestPayload(text: 'hi', lat: 22.3));
    expect(r1.succeeded, isFalse);
    expect(r1.shouldFallbackLocally, isTrue);
    expect(r2.succeeded, isFalse);
    expect(r2.shouldFallbackLocally, isTrue);
    expect(transport.calls, isEmpty);
  });
}
