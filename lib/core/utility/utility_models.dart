/// 香港公共設施離線資料集模型（對齊 `assets/utility/*.json` 及 `server/app/utility_lookup.py`）。
enum UtilityCategory {
  publicToilets(
    key: 'public_toilets',
    fileName: 'public_toilets.json',
    wireKind: 'toilet',
    displayNameTc: '公廁',
    voiceIntent: 'FIND_TOILET',
  ),
  petrolStations(
    key: 'petrol_stations',
    fileName: 'petrol_stations.json',
    wireKind: 'petrol',
    displayNameTc: '油站',
    voiceIntent: 'FIND_PETROL',
  ),
  evChargers(
    key: 'ev_chargers',
    fileName: 'ev_chargers.json',
    wireKind: 'ev_charger',
    displayNameTc: '充電站',
    voiceIntent: 'FIND_EV_CHARGER',
  ),
  aedLocations(
    key: 'aed_locations',
    fileName: 'aed_locations.json',
    wireKind: 'aed',
    displayNameTc: 'AED 除顫器',
    voiceIntent: 'FIND_AED',
  ),
  haAeHospitals(
    key: 'ha_ae_hospitals',
    fileName: 'ha_ae_hospitals.json',
    wireKind: 'ae_hospital',
    displayNameTc: '急症室',
    voiceIntent: 'FIND_AE_HOSPITAL',
  ),
  lpgStations(
    key: 'lpg_stations',
    fileName: 'lpg_stations.json',
    wireKind: 'lpg',
    displayNameTc: '石油氣站',
    voiceIntent: 'FIND_LPG',
  ),
  gpaCarparks(
    key: 'gpa_carparks',
    fileName: 'gpa_carparks.json',
    wireKind: 'gpa_carpark',
    displayNameTc: '政府停車場',
    voiceIntent: null,
  );

  const UtilityCategory({
    required this.key,
    required this.fileName,
    required this.wireKind,
    required this.displayNameTc,
    required this.voiceIntent,
  });

  final String key;
  final String fileName;
  final String wireKind;
  final String displayNameTc;
  final String? voiceIntent;

  String get assetPath => 'assets/utility/$fileName';

  static UtilityCategory? fromVoiceIntent(String? intent) {
    if (intent == null) return null;
    final normalized = intent.trim().toUpperCase();
    for (final category in UtilityCategory.values) {
      if (category.voiceIntent == normalized) return category;
    }
    return null;
  }

  static UtilityCategory? fromWireKind(String? kind) {
    if (kind == null) return null;
    final normalized = kind.trim().toLowerCase();
    for (final category in UtilityCategory.values) {
      if (category.wireKind == normalized) return category;
    }
    return null;
  }
}

class UtilityDatasetEntry {
  const UtilityDatasetEntry({
    required this.fileName,
    required this.count,
    required this.sha256,
    required this.bytes,
  });

  final String fileName;
  final int count;
  final String sha256;
  final int bytes;

  static UtilityDatasetEntry? fromJson(String fileName, Object? raw) {
    if (raw is! Map) return null;
    final count = (raw['count'] as num?)?.toInt();
    final sha256 = raw['sha256'] as String?;
    final bytes = (raw['bytes'] as num?)?.toInt() ?? 0;
    if (count == null || count < 0 || sha256 == null || sha256.isEmpty) {
      return null;
    }
    return UtilityDatasetEntry(
      fileName: fileName,
      count: count,
      sha256: sha256,
      bytes: bytes,
    );
  }
}

class UtilityManifestInfo {
  const UtilityManifestInfo({
    required this.schemaVersion,
    required this.updatedAtUtc,
    required this.datasets,
    this.source = 'bundled',
    this.remoteUpdateAvailable = false,
    this.changedFiles = const [],
    this.lastCheckedAtUtc,
  });

  final int schemaVersion;
  final String updatedAtUtc;
  final Map<String, UtilityDatasetEntry> datasets;
  final String source;
  final bool remoteUpdateAvailable;
  final List<String> changedFiles;
  final String? lastCheckedAtUtc;

  int get totalRecordCount =>
      datasets.values.fold<int>(0, (sum, entry) => sum + entry.count);

  int get datasetCount => datasets.length;

  String get versionLabel {
    final datePart = updatedAtUtc.length >= 10
        ? updatedAtUtc.substring(0, 10)
        : updatedAtUtc;
    return 'v$schemaVersion ($datePart)';
  }

  UtilityManifestInfo copyWith({
    String? source,
    bool? remoteUpdateAvailable,
    List<String>? changedFiles,
    String? lastCheckedAtUtc,
  }) {
    return UtilityManifestInfo(
      schemaVersion: schemaVersion,
      updatedAtUtc: updatedAtUtc,
      datasets: datasets,
      source: source ?? this.source,
      remoteUpdateAvailable:
          remoteUpdateAvailable ?? this.remoteUpdateAvailable,
      changedFiles: changedFiles ?? this.changedFiles,
      lastCheckedAtUtc: lastCheckedAtUtc ?? this.lastCheckedAtUtc,
    );
  }

  static UtilityManifestInfo? fromJson(
    Map<String, Object?> raw, {
    String source = 'bundled',
  }) {
    final version = (raw['schema_version'] as num?)?.toInt();
    final updatedAt = raw['updated_at_utc'] as String?;
    final rawDatasets = raw['datasets'];
    if (version == null || updatedAt == null || rawDatasets is! Map) {
      return null;
    }
    final datasets = <String, UtilityDatasetEntry>{};
    for (final entry in rawDatasets.entries) {
      final fileName = entry.key.toString();
      final parsed = UtilityDatasetEntry.fromJson(fileName, entry.value);
      if (parsed != null) datasets[fileName] = parsed;
    }
    return UtilityManifestInfo(
      schemaVersion: version,
      updatedAtUtc: updatedAt,
      datasets: Map<String, UtilityDatasetEntry>.unmodifiable(datasets),
      source: source,
    );
  }
}

class UtilityManifestCheckResult {
  const UtilityManifestCheckResult({
    required this.checked,
    required this.skippedReason,
    required this.updateAvailable,
    this.changedFiles = const [],
    this.remoteVersionLabel,
  });

  final bool checked;
  final String? skippedReason;
  final bool updateAvailable;
  final List<String> changedFiles;
  final String? remoteVersionLabel;
}

class UtilityCandidate {
  const UtilityCandidate({
    required this.kind,
    required this.id,
    required this.name,
    required this.address,
    required this.lat,
    required this.lng,
    required this.distanceM,
    this.district,
    this.source,
    this.accessible,
    this.universal,
    this.toiletType,
    this.openingHoursTc,
    this.nearestPetrolId,
    this.nearestPetrolName,
    this.nearestPetrolM,
    this.detailLocation,
    this.streetLevel,
    this.serviceHours,
    this.speeds = const {},
    this.plugs = const [],
    this.total,
    this.brand,
    this.region,
    this.companyTc,
    this.companyEn,
    this.dedicatedSite,
    this.code,
    this.nameEn,
    this.clusterTc,
    this.waitTimeStatus,
    this.waitTimeSummary,
    this.waitTimeUpdatedAt,
    this.waitTimeError,
    this.heightLimitM,
    this.heightLimitNote,
    this.is24h,
    this.nightOpen,
    this.weekendOpen,
  });

  final String kind;
  final String id;
  final String name;
  final String address;
  final double lat;
  final double lng;
  final int distanceM;
  final String? district;
  final String? source;
  final bool? accessible;
  final bool? universal;
  final String? toiletType;
  final String? openingHoursTc;
  final String? nearestPetrolId;
  final String? nearestPetrolName;
  final int? nearestPetrolM;
  final String? detailLocation;
  final bool? streetLevel;
  final String? serviceHours;
  final Map<String, int> speeds;
  final List<String> plugs;
  final int? total;
  final String? brand;
  final String? region;
  final String? companyTc;
  final String? companyEn;
  final bool? dedicatedSite;
  final String? code;
  final String? nameEn;
  final String? clusterTc;
  final String? waitTimeStatus;
  final String? waitTimeSummary;
  final String? waitTimeUpdatedAt;
  final String? waitTimeError;
  final double? heightLimitM;
  final String? heightLimitNote;
  final bool? is24h;
  final bool? nightOpen;
  final bool? weekendOpen;

  UtilityCategory? get category => UtilityCategory.fromWireKind(kind);

  bool get hasPairedPetrol =>
      nearestPetrolName != null &&
      nearestPetrolName!.trim().isNotEmpty &&
      nearestPetrolM != null &&
      nearestPetrolM! <= 500;

  bool get hasLiveWaitTime =>
      waitTimeStatus == 'ok' &&
      waitTimeSummary != null &&
      waitTimeSummary!.trim().isNotEmpty;

  String get formattedDistance {
    final safe = distanceM < 0 ? 0 : distanceM;
    if (safe >= 1000) {
      return '約 ${(safe / 1000.0).toStringAsFixed(1)} 公里';
    }
    return '約 $safe 米';
  }

  /// 生成精簡廣東話兩步確認提示句。
  String buildSpokenCue() {
    final distText = formattedDistance;
    switch (kind) {
      case 'toilet':
        if (hasPairedPetrol) {
          return '最近係$name，距離$distText，隔離 $nearestPetrolM 米有$nearestPetrolName（油站連廁所），幫你轉去好唔好？';
        }
        return '最近係$name，距離$distText，幫你轉去好唔好？';
      case 'ev_charger':
        final speedParts = <String>[
          if ((speeds['quick'] ?? 0) > 0 || (speeds['fast'] ?? 0) > 0) '快充',
          if ((speeds['medium'] ?? 0) > 0) '中充',
        ];
        final speedHint = speedParts.isEmpty ? '' : '（${speedParts.join('／')}）';
        final totalHint = total != null && total! > 0 ? '，共 $total 個位' : '';
        return '最近充電站係$name$speedHint，距離$distText$totalHint，幫你轉去好唔好？';
      case 'petrol':
        return '最近油站係$name，距離$distText，幫你轉去好唔好？';
      case 'lpg':
        final company = (companyTc ?? '').trim();
        return '最近石油氣站係$company$name，距離$distText，幫你轉去好唔好？';
      case 'aed':
        final floorLabel = streetLevel == true ? '地面層' : '室內';
        final detail = (detailLocation ?? '').trim();
        final locHint = detail.isEmpty ? floorLabel : '$floorLabel，$detail';
        return '最近 AED 喺$name（$locHint），距離$distText，幫你轉去好唔好？';
      case 'ae_hospital':
        final waitText = hasLiveWaitTime
            ? '非緊急輪候約 $waitTimeSummary'
            : '急症室輪候時間暫時未更新';
        return '最近急症室係$name，距離$distText，$waitText，幫你轉去好唔好？';
      default:
        return '最近係$name，距離$distText，幫你轉去好唔好？';
    }
  }

  /// 供 UI 卡片顯示嘅簡短副標題（油站連廁所／AED 地面層／急症室輪候／充電速度）。
  String? get metadataHint {
    switch (kind) {
      case 'toilet':
        if (hasPairedPetrol) {
          return '隔離 $nearestPetrolM 米有油站連廁所：$nearestPetrolName';
        }
        return accessible == true ? '設有無障礙廁所' : null;
      case 'aed':
        final floor = streetLevel == true ? '優先地面層（street_level）' : '室內位置';
        final detail = (detailLocation ?? '').trim();
        return detail.isEmpty ? floor : '$floor · $detail';
      case 'ae_hospital':
        return hasLiveWaitTime
            ? '非緊急輪候：約 $waitTimeSummary'
            : '急症室輪候時間暫時未更新';
      case 'ev_charger':
        final parts = <String>[
          if ((speeds['fast'] ?? 0) > 0) '高速 ${speeds['fast']}',
          if ((speeds['quick'] ?? 0) > 0) '快充 ${speeds['quick']}',
          if ((speeds['medium'] ?? 0) > 0) '中充 ${speeds['medium']}',
          if (total != null && total! > 0) '共 $total 位',
        ];
        return parts.isEmpty ? null : parts.join(' · ');
      case 'petrol':
        final b = (brand ?? '').trim();
        return b.isEmpty ? null : '品牌：$b';
      case 'lpg':
        final c = (companyTc ?? '').trim();
        if (c.isEmpty) return null;
        return dedicatedSite == true ? '$c（專用石油氣站）' : c;
      case 'gpa_carpark':
        final notes = <String>[
          if (heightLimitM != null) '限高 ${heightLimitM}m',
          if (is24h == true) '24小時',
        ];
        return notes.isEmpty ? null : notes.join(' · ');
      default:
        return null;
    }
  }

  Map<String, Object?> toJson() => {
        'kind': kind,
        'id': id,
        'name': name,
        'address': address,
        'lat': lat,
        'lng': lng,
        'distance_m': distanceM,
        'district': ?district,
        'source': ?source,
        'accessible': ?accessible,
        'universal': ?universal,
        'toilet_type': ?toiletType,
        'opening_hours_tc': ?openingHoursTc,
        'nearest_petrol_id': ?nearestPetrolId,
        'nearest_petrol_name': ?nearestPetrolName,
        'nearest_petrol_m': ?nearestPetrolM,
        'detail_location': ?detailLocation,
        'street_level': ?streetLevel,
        'service_hours': ?serviceHours,
        if (speeds.isNotEmpty) 'speeds': speeds,
        if (plugs.isNotEmpty) 'plugs': plugs,
        'total': ?total,
        'brand': ?brand,
        'region': ?region,
        'company_tc': ?companyTc,
        'company_en': ?companyEn,
        'dedicated_site': ?dedicatedSite,
        'code': ?code,
        'name_en': ?nameEn,
        'cluster_tc': ?clusterTc,
        'wait_time_status': ?waitTimeStatus,
        'wait_time_summary': ?waitTimeSummary,
        'wait_time_updated_at': ?waitTimeUpdatedAt,
        'wait_time_error': ?waitTimeError,
        'height_limit_m': ?heightLimitM,
        'height_limit_note': ?heightLimitNote,
        'is_24h': ?is24h,
        'night_open': ?nightOpen,
        'weekend_open': ?weekendOpen,
      };

  static UtilityCandidate? fromJson(Map<String, Object?> raw) {
    final lat = _numToDouble(raw['lat']);
    final lng = _numToDouble(raw['lng']);
    if (lat == null || lng == null) return null;
    final kind = (raw['kind'] as String?)?.trim() ?? '';
    if (kind.isEmpty) return null;
    final speedsRaw = raw['speeds'];
    final speeds = <String, int>{};
    if (speedsRaw is Map) {
      for (final entry in speedsRaw.entries) {
        final v = entry.value;
        if (v is num && v.isFinite) speeds[entry.key.toString()] = v.toInt();
      }
    }
    final plugsRaw = raw['plugs'];
    final plugs = plugsRaw is List
        ? plugsRaw.whereType<String>().toList(growable: false)
        : const <String>[];
    return UtilityCandidate(
      kind: kind,
      id: (raw['id'] as String?) ?? '',
      name: (raw['name'] as String?) ?? (raw['name_tc'] as String?) ?? '',
      address:
          (raw['address'] as String?) ?? (raw['address_tc'] as String?) ?? '',
      lat: lat,
      lng: lng,
      distanceM: (raw['distance_m'] as num?)?.round() ?? 0,
      district: raw['district'] as String?,
      source: raw['source'] as String?,
      accessible: raw['accessible'] as bool?,
      universal: raw['universal'] as bool?,
      toiletType: raw['toilet_type'] as String?,
      openingHoursTc: raw['opening_hours_tc'] as String?,
      nearestPetrolId: raw['nearest_petrol_id'] as String?,
      nearestPetrolName: raw['nearest_petrol_name'] as String?,
      nearestPetrolM: (raw['nearest_petrol_m'] as num?)?.round(),
      detailLocation: raw['detail_location'] as String?,
      streetLevel: raw['street_level'] as bool?,
      serviceHours: raw['service_hours'] as String?,
      speeds: speeds,
      plugs: plugs,
      total: (raw['total'] as num?)?.toInt(),
      brand: raw['brand'] as String?,
      region: raw['region'] as String?,
      companyTc: raw['company_tc'] as String?,
      companyEn: raw['company_en'] as String?,
      dedicatedSite: raw['dedicated_site'] as bool?,
      code: raw['code'] as String?,
      nameEn: raw['name_en'] as String?,
      clusterTc: raw['cluster_tc'] as String?,
      waitTimeStatus: raw['wait_time_status'] as String?,
      waitTimeSummary: raw['wait_time_summary'] as String?,
      waitTimeUpdatedAt: raw['wait_time_updated_at'] as String?,
      waitTimeError: raw['wait_time_error'] as String?,
      heightLimitM: _numToDouble(raw['height_limit_m']),
      heightLimitNote: raw['height_limit_note'] as String?,
      is24h: raw['is_24h'] as bool?,
      nightOpen: raw['night_open'] as bool?,
      weekendOpen: raw['weekend_open'] as bool?,
    );
  }

  static double? _numToDouble(Object? value) {
    if (value is num && value.isFinite) return value.toDouble();
    return null;
  }
}
