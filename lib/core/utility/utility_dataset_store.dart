import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart' show rootBundle;

import '../scoring/hk_geo.dart';
import '../trip/prefs_port.dart';
import 'utility_models.dart';

typedef UtilityAssetLoader = Future<String> Function(String assetPath);
typedef UtilityRemoteManifestFetcher = Future<String?> Function(Uri uri);

/// 管理 Step 1 `assets/utility/` 七類香港公共設施離線資料集：
/// - 延遲載入及記憶體快取
/// - Haversine 最近點搜尋（全部 7 類）
/// - 保留資料集規則：AED 優先 `street_level == true`、公廁附帶 `<=500m` 油站連廁所資訊、
///   急症室離線時明確標註輪候時間暫時未更新（絕不偽造數字）
/// - 非阻塞背景 `manifest.json` 版本／SHA-256 檢查（離線或失敗時優雅略過）
class UtilityDatasetStore {
  UtilityDatasetStore({
    UtilityAssetLoader? loadAsset,
    this._fetchRemoteManifest,
    this.remoteManifestUri,
    this._prefs,
    DateTime Function()? nowUtc,
  })  : _loadAsset = loadAsset ?? rootBundle.loadString,
        _nowUtc = nowUtc ?? (() => DateTime.now().toUtc());

  static const String manifestAssetPath = 'assets/utility/manifest.json';
  static const String manifestCheckPrefKey = 'hkp_utility_manifest_check_v1';
  static const int defaultAedStreetLevelBandMeters = 150;
  static const int defaultToiletPetrolPairMaxMeters = 500;
  static const int defaultManifestTimeoutMs = 2500;

  final UtilityAssetLoader _loadAsset;
  final UtilityRemoteManifestFetcher? _fetchRemoteManifest;
  final Uri? remoteManifestUri;
  PrefsPort? _prefs;
  final DateTime Function() _nowUtc;

  UtilityManifestInfo? _manifest;
  final Map<UtilityCategory, List<Map<String, Object?>>> _records = {};

  UtilityManifestInfo? get cachedManifest => _manifest;

  void attachPrefs(PrefsPort prefs) {
    _prefs = prefs;
  }

  Future<UtilityManifestInfo?> loadManifest() async {
    final existing = _manifest;
    if (existing != null) return existing;
    try {
      final raw = await _loadAsset(manifestAssetPath);
      final decoded = jsonDecode(raw);
      if (decoded is! Map) return null;
      var info = UtilityManifestInfo.fromJson(
        Map<String, Object?>.from(decoded),
        source: 'bundled',
      );
      if (info == null) return null;
      info = _mergeCachedCheck(info);
      _manifest = info;
      return info;
    } catch (_) {
      return null;
    }
  }

  UtilityManifestInfo _mergeCachedCheck(UtilityManifestInfo bundled) {
    final stored = _prefs?.getString(manifestCheckPrefKey);
    if (stored == null || stored.isEmpty) return bundled;
    try {
      final decoded = jsonDecode(stored);
      if (decoded is! Map) return bundled;
      final map = Map<String, Object?>.from(decoded);
      final rawChanged = map['changed_files'];
      final changed = rawChanged is List
          ? rawChanged.whereType<String>().toList(growable: false)
          : const <String>[];
      return bundled.copyWith(
        remoteUpdateAvailable: map['update_available'] == true,
        changedFiles: changed,
        lastCheckedAtUtc: map['last_checked_at_utc'] as String?,
      );
    } catch (_) {
      return bundled;
    }
  }

  Future<List<Map<String, Object?>>> loadCategory(
    UtilityCategory category,
  ) async {
    final cached = _records[category];
    if (cached != null) return cached;
    try {
      final raw = await _loadAsset(category.assetPath);
      final decoded = jsonDecode(raw);
      if (decoded is! List) return const [];
      final list = <Map<String, Object?>>[];
      for (final item in decoded) {
        if (item is! Map) continue;
        final map = Map<String, Object?>.from(item);
        final lat = map['lat'];
        final lng = map['lng'];
        if (lat is num && lat.isFinite && lng is num && lng.isFinite) {
          list.add(map);
        }
      }
      final unmodifiable = List<Map<String, Object?>>.unmodifiable(list);
      _records[category] = unmodifiable;
      return unmodifiable;
    } catch (_) {
      return const [];
    }
  }

  Future<UtilityCandidate?> findNearestForIntent(
    String intent, {
    required double lat,
    required double lng,
  }) async {
    final category = UtilityCategory.fromVoiceIntent(intent);
    if (category == null) return null;
    return findNearest(category, lat: lat, lng: lng);
  }

  Future<UtilityCandidate?> findNearest(
    UtilityCategory category, {
    required double lat,
    required double lng,
    int aedStreetLevelBandMeters = defaultAedStreetLevelBandMeters,
  }) async {
    final records = await loadCategory(category);
    if (records.isEmpty) return null;

    if (category == UtilityCategory.aedLocations) {
      return _findNearestAed(
        records,
        lat: lat,
        lng: lng,
        streetLevelBandMeters: aedStreetLevelBandMeters,
      );
    }

    Map<String, Object?>? bestRecord;
    int? bestDist;
    for (final record in records) {
      final dist = _distanceM(lat, lng, record);
      if (bestDist == null || dist < bestDist) {
        bestDist = dist;
        bestRecord = record;
      }
    }
    if (bestRecord == null || bestDist == null) return null;

    return _toCandidate(category, bestRecord, bestDist);
  }

  UtilityCandidate _findNearestAed(
    List<Map<String, Object?>> records, {
    required double lat,
    required double lng,
    required int streetLevelBandMeters,
  }) {
    Map<String, Object?> overallBest = records.first;
    int overallMinDist = _distanceM(lat, lng, overallBest);
    final scored = <(int, Map<String, Object?>)>[(overallMinDist, overallBest)];

    for (var i = 1; i < records.length; i++) {
      final record = records[i];
      final dist = _distanceM(lat, lng, record);
      scored.add((dist, record));
      if (dist < overallMinDist) {
        overallMinDist = dist;
        overallBest = record;
      }
    }

    // 優先地面層 AED（與後端 server/app/utility_lookup.py 同一 150m 距離帶規則）。
    Map<String, Object?>? streetBest;
    int? streetBestDist;
    final maxBandDist = overallMinDist + streetLevelBandMeters;
    for (final (dist, record) in scored) {
      if (dist <= maxBandDist && record['street_level'] == true) {
        if (streetBestDist == null || dist < streetBestDist) {
          streetBestDist = dist;
          streetBest = record;
        }
      }
    }

    final chosen = streetBest ?? overallBest;
    final chosenDist = streetBestDist ?? overallMinDist;
    return _toCandidate(UtilityCategory.aedLocations, chosen, chosenDist);
  }

  UtilityCandidate _toCandidate(
    UtilityCategory category,
    Map<String, Object?> record,
    int distanceM,
  ) {
    final lat = (record['lat'] as num).toDouble();
    final lng = (record['lng'] as num).toDouble();
    final id = (record['id'] as String?) ?? '';

    switch (category) {
      case UtilityCategory.publicToilets:
        final rawPetrolName = record['nearest_petrol_name'] as String?;
        final rawPetrolM = (record['nearest_petrol_m'] as num?)?.round();
        final paired = rawPetrolName != null &&
            rawPetrolName.trim().isNotEmpty &&
            rawPetrolM != null &&
            rawPetrolM <= defaultToiletPetrolPairMaxMeters;
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name_tc'] as String?) ??
              (record['name'] as String?) ??
              '',
          address: (record['address_tc'] as String?) ?? '',
          district: record['district'] as String?,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
          source: record['source'] as String?,
          accessible: record['accessible'] as bool?,
          universal: record['universal'] as bool?,
          toiletType: record['toilet_type'] as String?,
          openingHoursTc: record['opening_hours_tc'] as String?,
          nearestPetrolId:
              paired ? (record['nearest_petrol_id'] as String?) : null,
          nearestPetrolName: paired ? rawPetrolName.trim() : null,
          nearestPetrolM: paired ? rawPetrolM : null,
        );
      case UtilityCategory.petrolStations:
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name'] as String?) ??
              (record['name_tc'] as String?) ??
              '',
          address: (record['address'] as String?) ?? '',
          lat: lat,
          lng: lng,
          distanceM: distanceM,
          brand: record['brand'] as String?,
          region: record['region'] as String?,
        );
      case UtilityCategory.evChargers:
        final rawSpeeds = record['speeds'];
        final speeds = <String, int>{};
        if (rawSpeeds is Map) {
          for (final entry in rawSpeeds.entries) {
            final v = entry.value;
            if (v is num && v.isFinite) {
              speeds[entry.key.toString()] = v.toInt();
            }
          }
        }
        final rawPlugs = record['plugs'];
        final plugs = rawPlugs is List
            ? rawPlugs.whereType<String>().toList(growable: false)
            : const <String>[];
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name_tc'] as String?) ?? '',
          address: (record['address_tc'] as String?) ?? '',
          district: record['district'] as String?,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
          speeds: speeds,
          plugs: plugs,
          total: (record['total'] as num?)?.toInt(),
        );
      case UtilityCategory.aedLocations:
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name_tc'] as String?) ?? '',
          address: (record['address_tc'] as String?) ?? '',
          detailLocation: (record['detail_location'] as String?) ?? '',
          streetLevel: record['street_level'] == true,
          serviceHours: record['service_hours'] as String?,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
        );
      case UtilityCategory.haAeHospitals:
        // 離線降級絕不偽造輪候時間；明確標註 unavailable，口播「急症室輪候時間暫時未更新」。
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          code: record['code'] as String?,
          name: (record['name_tc'] as String?) ?? '',
          nameEn: record['name_en'] as String?,
          address: (record['address_tc'] as String?) ?? '',
          district: record['district'] as String?,
          clusterTc: record['cluster_tc'] as String?,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
          waitTimeStatus: 'unavailable',
          waitTimeSummary: null,
          waitTimeError: 'offline_fallback',
        );
      case UtilityCategory.lpgStations:
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name_tc'] as String?) ?? '',
          address: (record['name_tc'] as String?) ?? '',
          district: record['district'] as String?,
          companyTc: record['company_tc'] as String?,
          companyEn: record['company_en'] as String?,
          dedicatedSite: record['dedicated_site'] == true,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
        );
      case UtilityCategory.gpaCarparks:
        final rawHeight = record['height_limit_m'];
        return UtilityCandidate(
          kind: category.wireKind,
          id: id,
          name: (record['name_tc'] as String?) ?? '',
          address: (record['address_tc'] as String?) ?? '',
          district: record['district'] as String?,
          lat: lat,
          lng: lng,
          distanceM: distanceM,
          heightLimitM: rawHeight is num && rawHeight.isFinite
              ? rawHeight.toDouble()
              : null,
          heightLimitNote: record['height_limit_note'] as String?,
          is24h: record['is_24h'] == true,
          nightOpen: record['night_open'] == true,
          weekendOpen: record['weekend_open'] == true,
          openingHoursTc: record['opening_hours_tc'] as String?,
        );
    }
  }

  static int _distanceM(double lat, double lng, Map<String, Object?> record) {
    final targetLat = (record['lat'] as num).toDouble();
    final targetLng = (record['lng'] as num).toDouble();
    return GeoUtils.haversineMeters(lat, lng, targetLat, targetLng).round();
  }

  /// 非阻塞背景 `manifest.json` 版本及 SHA-256 校驗（離線或失敗時優雅略過，唔拋例外）。
  Future<UtilityManifestCheckResult> checkManifestUpdateInBackground({
    bool isOnline = true,
  }) async {
    if (!isOnline) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'offline',
        updateAvailable: false,
      );
    }
    final uri = remoteManifestUri;
    final fetcher = _fetchRemoteManifest;
    if (uri == null && fetcher == null) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'no_remote_manifest_configured',
        updateAvailable: false,
      );
    }
    final bundled = await loadManifest();
    if (bundled == null) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'missing_bundled_manifest',
        updateAvailable: false,
      );
    }
    String? body;
    try {
      body = fetcher != null
          ? await fetcher(uri ?? Uri.parse('https://invalid.local/manifest.json'))
          : await _defaultFetchManifest(uri!);
    } catch (_) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'fetch_error',
        updateAvailable: false,
      );
    }
    if (body == null || body.trim().isEmpty) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'empty_response',
        updateAvailable: false,
      );
    }
    final UtilityManifestInfo? remote;
    try {
      final decoded = jsonDecode(body);
      if (decoded is! Map) {
        return const UtilityManifestCheckResult(
          checked: false,
          skippedReason: 'invalid_json',
          updateAvailable: false,
        );
      }
      remote = UtilityManifestInfo.fromJson(
        Map<String, Object?>.from(decoded),
        source: 'remote',
      );
    } catch (_) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'invalid_json',
        updateAvailable: false,
      );
    }
    if (remote == null) {
      return const UtilityManifestCheckResult(
        checked: false,
        skippedReason: 'invalid_manifest',
        updateAvailable: false,
      );
    }

    final changed = <String>[];
    for (final entry in remote.datasets.entries) {
      final local = bundled.datasets[entry.key];
      if (local == null || local.sha256 != entry.value.sha256) {
        changed.add(entry.key);
      }
    }
    final updateAvailable = changed.isNotEmpty ||
        remote.schemaVersion != bundled.schemaVersion ||
        remote.updatedAtUtc != bundled.updatedAtUtc;
    final checkedAt = _nowUtc().toIso8601String();
    _manifest = bundled.copyWith(
      remoteUpdateAvailable: updateAvailable,
      changedFiles: List<String>.unmodifiable(changed),
      lastCheckedAtUtc: checkedAt,
    );
    _prefs?.putString(
      manifestCheckPrefKey,
      jsonEncode({
        'update_available': updateAvailable,
        'changed_files': changed,
        'remote_schema_version': remote.schemaVersion,
        'remote_updated_at_utc': remote.updatedAtUtc,
        'last_checked_at_utc': checkedAt,
      }),
    );
    return UtilityManifestCheckResult(
      checked: true,
      skippedReason: null,
      updateAvailable: updateAvailable,
      changedFiles: List<String>.unmodifiable(changed),
      remoteVersionLabel: remote.versionLabel,
    );
  }

  static Future<String?> _defaultFetchManifest(Uri uri) async {
    if (uri.scheme.toLowerCase() != 'https') return null;
    final client = HttpClient();
    try {
      return await () async {
        final request = await client.getUrl(uri);
        request.followRedirects = false;
        final response = await request.close();
        if (response.statusCode < 200 || response.statusCode > 299) {
          return null;
        }
        return await response.transform(utf8.decoder).join();
      }()
          .timeout(
        const Duration(milliseconds: defaultManifestTimeoutMs),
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
}
