import 'package:copilot/core/scoring/hk_geo.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('HkRegion', () {
    test('fromCode parses aliases case-insensitively and handles unknown', () {
      expect(HkRegion.fromCode('HKI'), HkRegion.hki);
      expect(HkRegion.fromCode(' hki '), HkRegion.hki);
      expect(HkRegion.fromCode('hk_island'), HkRegion.hki);
      expect(HkRegion.fromCode('港島'), HkRegion.hki);

      expect(HkRegion.fromCode('KLN'), HkRegion.kln);
      expect(HkRegion.fromCode('kowloon'), HkRegion.kln);
      expect(HkRegion.fromCode('九龍'), HkRegion.kln);

      expect(HkRegion.fromCode('NT'), HkRegion.nt);
      expect(HkRegion.fromCode('new_territories'), HkRegion.nt);
      expect(HkRegion.fromCode('新界'), HkRegion.nt);

      expect(HkRegion.fromCode('ISLANDS'), HkRegion.islands);
      expect(HkRegion.fromCode('lantau'), HkRegion.islands);
      expect(HkRegion.fromCode('離島'), HkRegion.islands);

      expect(HkRegion.fromCode(null), HkRegion.unknown);
      expect(HkRegion.fromCode(''), HkRegion.unknown);
      expect(HkRegion.fromCode('OTHER'), HkRegion.unknown);
    });

    test('fromDistrict maps all 18 Hong Kong districts', () {
      for (final d in ['中西', '中西區', '灣仔', '灣仔區', '東', '東區', '南', '南區']) {
        expect(HkRegion.fromDistrict(d), HkRegion.hki, reason: d);
      }
      for (final d in ['油尖旺', '深水埗', '九龍城', '黃大仙', '觀塘', '油尖旺區']) {
        expect(HkRegion.fromDistrict(d), HkRegion.kln, reason: d);
      }
      for (final d in ['葵青', '荃灣', '屯門', '元朗', '北', '大埔', '沙田', '西貢', '沙田區']) {
        expect(HkRegion.fromDistrict(d), HkRegion.nt, reason: d);
      }
      expect(HkRegion.fromDistrict('離島'), HkRegion.islands);
      expect(HkRegion.fromDistrict('離島區'), HkRegion.islands);
      expect(HkRegion.fromDistrict(null), HkRegion.unknown);
      expect(HkRegion.fromDistrict('不存在'), HkRegion.unknown);
    });

    test('cross-harbour matrix', () {
      expect(HkRegion.hki.isCrossHarbourWith(HkRegion.kln), isTrue);
      expect(HkRegion.hki.isCrossHarbourWith(HkRegion.nt), isTrue);
      expect(HkRegion.kln.isCrossHarbourWith(HkRegion.hki), isTrue);
      expect(HkRegion.nt.isCrossHarbourWith(HkRegion.hki), isTrue);

      // KLN and NT share the mainland and are NOT cross-harbour.
      expect(HkRegion.kln.isCrossHarbourWith(HkRegion.nt), isFalse);
      expect(HkRegion.nt.isCrossHarbourWith(HkRegion.kln), isFalse);

      // Same region is never cross-harbour.
      expect(HkRegion.hki.isCrossHarbourWith(HkRegion.hki), isFalse);
      expect(HkRegion.kln.isCrossHarbourWith(HkRegion.kln), isFalse);
      expect(HkRegion.nt.isCrossHarbourWith(HkRegion.nt), isFalse);
      expect(HkRegion.islands.isCrossHarbourWith(HkRegion.islands), isFalse);

      // Islands vs HKI/KLN/NT are separated by water.
      expect(HkRegion.islands.isCrossHarbourWith(HkRegion.hki), isTrue);
      expect(HkRegion.islands.isCrossHarbourWith(HkRegion.kln), isTrue);
      expect(HkRegion.islands.isCrossHarbourWith(HkRegion.nt), isTrue);

      // Unknown never excludes.
      expect(HkRegion.unknown.isCrossHarbourWith(HkRegion.hki), isFalse);
      expect(HkRegion.hki.isCrossHarbourWith(HkRegion.unknown), isFalse);
      expect(HkRegion.unknown.isCrossHarbourWith(HkRegion.unknown), isFalse);
    });
  });

  group('GeoUtils.haversineMeters', () {
    test('returns 0 for identical coordinates', () {
      expect(
        GeoUtils.haversineMeters(22.28463, 114.15806, 22.28463, 114.15806),
        0.0,
      );
    });

    test('computes reasonable Hong Kong cross-harbour and local distances', () {
      // IFC (Central) to Harbour City (TST): ~1.84 km across Victoria Harbour.
      final ifcToHc = GeoUtils.haversineMeters(
        22.28463,
        114.15806,
        22.29835,
        114.16810,
      );
      expect(ifcToHc, inInclusiveRange(1750, 1950));

      // ~1000 m north at same longitude.
      final latDelta1000m = 1000.0 / 111194.9266;
      final north1k = GeoUtils.haversineMeters(
        22.30,
        114.17,
        22.30 + latDelta1000m,
        114.17,
      );
      expect(north1k, closeTo(1000.0, 0.5));
    });
  });
}
