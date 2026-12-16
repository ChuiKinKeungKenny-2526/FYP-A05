import 'dart:math';

/// Hong Kong macro-region tags used for cross-harbour exclusion.
enum HkRegion {
  hki,
  kln,
  nt,
  islands,
  unknown;

  String get code => switch (this) {
        HkRegion.hki => 'HKI',
        HkRegion.kln => 'KLN',
        HkRegion.nt => 'NT',
        HkRegion.islands => 'ISLANDS',
        HkRegion.unknown => 'UNKNOWN',
      };

  static HkRegion fromCode(String? raw) {
    if (raw == null) return HkRegion.unknown;
    final normalized = raw.trim().toUpperCase();
    if (normalized.isEmpty) return HkRegion.unknown;
    return switch (normalized) {
      'HKI' || 'HK' || 'HK_ISLAND' || '港島' => HkRegion.hki,
      'KLN' || 'KOWLOON' || '九龍' => HkRegion.kln,
      'NT' || 'NEW_TERRITORIES' || '新界' => HkRegion.nt,
      'ISLANDS' || 'LANTAU' || '離島' => HkRegion.islands,
      _ => HkRegion.unknown,
    };
  }

  /// Maps Hong Kong 18-district labels (with or without trailing '區') to macro-regions.
  static HkRegion fromDistrict(String? district) {
    if (district == null) return HkRegion.unknown;
    var trimmed = district.trim();
    if (trimmed.isEmpty) return HkRegion.unknown;
    if (trimmed.endsWith('區') && trimmed.length > 1) {
      trimmed = trimmed.substring(0, trimmed.length - 1);
    }
    return switch (trimmed) {
      '中西' || '灣仔' || '東' || '南' => HkRegion.hki,
      '油尖旺' || '深水埗' || '九龍城' || '黃大仙' || '觀塘' => HkRegion.kln,
      '葵青' || '荃灣' || '屯門' || '元朗' || '北' || '大埔' || '沙田' || '西貢' => HkRegion.nt,
      '離島' => HkRegion.islands,
      _ => HkRegion.unknown,
    };
  }

  /// Returns true when travelling between `this` and [other] requires crossing
  /// the harbour / sea barrier. `KLN` and `NT` share the mainland landmass and
  /// are NOT cross-harbour with each other. Unknown regions never exclude.
  bool isCrossHarbourWith(HkRegion other) {
    if (this == HkRegion.unknown || other == HkRegion.unknown) {
      return false;
    }
    return _landmassGroup(this) != _landmassGroup(other);
  }

  static String _landmassGroup(HkRegion region) => switch (region) {
        HkRegion.hki => 'HKI',
        HkRegion.kln || HkRegion.nt => 'MAINLAND',
        HkRegion.islands => 'ISLANDS',
        HkRegion.unknown => 'UNKNOWN',
      };
}

/// Pure geographic math helpers.
class GeoUtils {
  GeoUtils._();

  static const double earthRadiusMeters = 6371000.0;

  static double haversineMeters(
    double lat1,
    double lng1,
    double lat2,
    double lng2,
  ) {
    final rLat1 = _toRadians(lat1);
    final rLat2 = _toRadians(lat2);
    final dLat = _toRadians(lat2 - lat1);
    final dLng = _toRadians(lng2 - lng1);

    final sinHalfLat = sin(dLat / 2.0);
    final sinHalfLng = sin(dLng / 2.0);
    final a = sinHalfLat * sinHalfLat +
        cos(rLat1) * cos(rLat2) * sinHalfLng * sinHalfLng;
    final c = 2.0 * atan2(sqrt(max(0.0, a)), sqrt(max(0.0, 1.0 - a)));
    return earthRadiusMeters * c;
  }

  static double _toRadians(double degrees) => degrees * pi / 180.0;
}
