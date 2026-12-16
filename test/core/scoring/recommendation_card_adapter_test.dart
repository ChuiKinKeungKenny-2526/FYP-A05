import 'dart:math';

import 'package:copilot/core/net/recommend_response.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:copilot/core/poi/local_poi_trie.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/scoring/scoring.dart';
import 'package:flutter_test/flutter_test.dart';

const double _destLat = 22.3180;
const double _destLng = 114.1686;

double _latNorth(double meters, {double baseLat = _destLat}) =>
    baseLat + (meters / GeoUtils.earthRadiusMeters) * (180.0 / pi);

RecommendationCard _makeCard(
  String id, {
  String name = '',
  String type = 'INDOOR',
  int vacancies = 10,
  int distanceMeters = 200,
  bool isStale = false,
  double? gateLat,
  double? gateLng,
  String availability = CardAvailability.available,
  bool commitAllowed = true,
  String? region,
  String? district,
  String? sourceUpdatedAt,
  String? vacancyStatus,
  int activeLocks = 0,
  double? etaSeconds,
  bool crowdWarning = false,
  bool rankCapped = false,
}) {
  return RecommendationCard(
    carparkId: id,
    name: name.isEmpty ? id : name,
    type: type,
    vacancies: vacancies,
    distanceMeters: distanceMeters,
    feeSummary: '',
    spokenCue: '去$id',
    isStale: isStale,
    gateLat: gateLat,
    gateLng: gateLng,
    availability: availability,
    commitAllowed: commitAllowed,
    region: region,
    district: district,
    sourceUpdatedAt: sourceUpdatedAt,
    vacancyStatus: vacancyStatus,
    activeLocks: activeLocks,
    etaSeconds: etaSeconds,
    crowdWarning: crowdWarning,
    rankCapped: rankCapped,
  );
}

void main() {
  group('RecommendationCardAdapter', () {
    test('uses serverNow + sourceSnapshotTs/dataAgeSeconds for 7.5-minute unknown rule', () {
      const freshResp = RecommendResponse(
        status: 'SUCCESS',
        sourceStatus: 'ok',
        sourceSnapshotTs: '2026-12-16T10:00:00Z',
        serverNow: '2026-12-16T10:07:30Z', // exactly 450 s -> still valid
        dataAgeSeconds: 450,
      );
      final fresh = RecommendationCardAdapter.score(
        cards: [_makeCard('FRESH', vacancies: 8)],
        response: freshResp,
        destLat: _destLat,
        destLng: _destLng,
      );
      expect(fresh.cards.single.vacancyUnknown, isFalse);
      expect(fresh.cards.single.isBackup, isFalse);
      expect(fresh.primaryCardCount, 1);

      const expiredResp = RecommendResponse(
        status: 'SUCCESS',
        sourceStatus: 'ok',
        sourceSnapshotTs: '2026-12-16T10:00:00Z',
        serverNow: '2026-12-16T10:07:31Z', // 451 s -> unknown
        dataAgeSeconds: 451,
      );
      final expired = RecommendationCardAdapter.score(
        cards: [_makeCard('EXPIRED', vacancies: 8)],
        response: expiredResp,
        destLat: _destLat,
        destLng: _destLng,
      );
      expect(expired.cards.single.vacancyUnknown, isTrue);
      expect(expired.cards.single.isBackup, isTrue);
      expect(expired.result.allTightBackupOnly, isTrue);
      expect(expired.primaryCardCount, 0);
    });

    test('treats legacy/fixture responses without timestamps as fresh unless isStale or degraded', () {
      const okNoTs = RecommendResponse(
        status: 'SUCCESS',
        sourceStatus: 'ok',
        sourceSnapshotTs: '',
        serverNow: '',
        dataAgeSeconds: 0,
      );
      final resOk = RecommendationCardAdapter.score(
        cards: [_makeCard('OK', vacancies: 5)],
        response: okNoTs,
      );
      expect(resOk.cards.single.vacancyUnknown, isFalse);
      expect(resOk.primaryCardCount, 1);

      const degraded = RecommendResponse(
        status: 'SUCCESS',
        sourceStatus: 'degraded',
      );
      final resDegraded = RecommendationCardAdapter.score(
        cards: [_makeCard('DEG', vacancies: 5)],
        response: degraded,
      );
      expect(resDegraded.cards.single.vacancyUnknown, isTrue);
      expect(resDegraded.cards.single.isBackup, isTrue);
      expect(resDegraded.result.allTightBackupOnly, isTrue);
    });

    test('handles null or (0,0) coordinates safely without breaking distance filtering', () {
      final res = RecommendationCardAdapter.score(
        cards: [
          _makeCard('NEAR', distanceMeters: 400, gateLat: null, gateLng: null),
          _makeCard('ZERO_COORD', distanceMeters: 800, gateLat: 0, gateLng: 0),
          _makeCard('FAR', distanceMeters: 2200, gateLat: null, gateLng: null),
        ],
        destLat: 0,
        destLng: 0,
      );
      expect(res.cards.map((c) => c.carparkId), ['NEAR', 'ZERO_COORD']);
      expect(res.cards[0].distanceMeters, 400);
      expect(res.cards[1].distanceMeters, 800);
    });

    test('computes haversine distance when real destination & gate coordinates exist', () {
      final gateLat = _latNorth(600);
      final res = RecommendationCardAdapter.score(
        cards: [
          _makeCard('REAL', distanceMeters: 99, gateLat: gateLat, gateLng: _destLng),
        ],
        destLat: _destLat,
        destLng: _destLng,
      );
      expect(res.cards.single.distanceMeters, closeTo(600, 2));
    });

    test('enforces cross-harbour exclusion from explicit region, district, and LocalPoiTrie while allowing HkRegion.unknown', () {
      final trie = LocalPoiTrie.fromJsonString(
        '{"pois":['
        '{"id":"m:central","t":"M","zh":"置地廣場","en":"Landmark","a":[],"d":"中西","la":22.2814,"lo":114.1580},'
        '{"id":"m:tst","t":"M","zh":"海港城","en":"Harbour City","a":[],"d":"油尖旺","la":22.2983,"lo":114.1681}'
        ']}',
      );

      final res = RecommendationCardAdapter.score(
        cards: [
          _makeCard('HKI_OK', district: '中西區', distanceMeters: 300),
          _makeCard('KLN_TRIE', name: '海港城', distanceMeters: 200),
          _makeCard('KLN_REGION', region: 'KLN', distanceMeters: 150),
          _makeCard('UNK_REGION', name: '未知神秘場', distanceMeters: 500),
        ],
        destLat: 22.2814,
        destLng: 114.1580,
        destPoiId: 'm:central',
        trie: trie,
      );
      expect(res.cards.map((c) => c.carparkId), ['HKI_OK', 'UNK_REGION']);
    });

    test('applies DriverPreference, detour penalty, crowd rank cap, and 3 primary + 2 backup cap', () {
      final candidates = [
        for (var i = 0; i < 6; i++)
          _makeCard(
            'INDOOR_$i',
            type: 'INDOOR',
            vacancies: 10,
            distanceMeters: 200 + i * 100,
          ),
        _makeCard(
          'METER_1',
          type: 'METER',
          vacancies: 6,
          distanceMeters: 600,
        ),
      ];

      final indoorOnly = RecommendationCardAdapter.score(
        cards: candidates,
        preference: DriverPreference.indoorOnly,
      );
      expect(indoorOnly.cards.length, 5);
      expect(indoorOnly.cards.any((c) => c.carparkId == 'METER_1'), isFalse);
      expect(indoorOnly.primaryCardCount, 3);
      expect(indoorOnly.cards.sublist(0, 3).every((c) => !c.isBackup), isTrue);
      expect(indoorOnly.cards.sublist(3).every((c) => c.isBackup), isTrue);

      final metersFocus = RecommendationCardAdapter.score(
        cards: candidates,
        preference: DriverPreference.metersFocus,
      );
      expect(metersFocus.cards.first.carparkId, 'METER_1');
      expect(metersFocus.cards.length, 5);

      final detourAndCrowd = RecommendationCardAdapter.score(
        cards: [
          _makeCard('CAPPED', distanceMeters: 50, vacancies: 15, rankCapped: true),
          _makeCard('DETOUR', distanceMeters: 100, vacancies: 15, etaSeconds: 960),
          _makeCard('FAST', distanceMeters: 500, vacancies: 1, etaSeconds: 120),
        ],
        preference: DriverPreference.smartHybrid,
      );
      expect(detourAndCrowd.cards.first.carparkId, 'FAST');
      expect(detourAndCrowd.cards.last.carparkId, 'DETOUR');
    });
  });
}
