import '../constants/native_config.dart';

/// Pure Dart configuration for the client-side parking recommendation scoring
/// and filtering engine (DEC-026).
class ScoringConfig {
  static const String defaultConfigVersion = 'default';
  static const String defaultExperimentArm = 'active';
  static const Set<String> validExperimentArms = {'active', 'canary'};

  const ScoringConfig({
    this.wDist = NativeConfig.SCORE_WEIGHT_DIST,
    this.wVac = NativeConfig.SCORE_WEIGHT_VAC,
    this.dMaxMeters = NativeConfig.SCORE_D_MAX_M + 0.0,
    this.vacancyScoreDenominator = 15.0,
    this.vacancyUnknownThresholdSeconds = 450.0,
    this.detourThresholdSeconds = 180.0,
    this.detourPenaltyPerMinute = 5.0,
    this.maxPrimaryCards = 3,
    this.maxBackupCards = 2,
    this.perkBonusPoints = 15.0,
    this.perksVerifiedThreshold = 0.8,
    this.painGeneralPenaltyPoints = 20.0,
    this.painChronicPenaltyPoints = 40.0,
    this.crowdReportPenaltyPoints = 45.0,
    this.crowdRankCapMinSources = 2,
    this.randomJitterMaxPoints = 5.0,
    this.scarcityExpandMultiplier = 2.0,
    this.configVersion = defaultConfigVersion,
    this.experimentArm = defaultExperimentArm,
    this.appliedOverlays = const <String>[],
  })  : assert(dMaxMeters > 0),
        assert(vacancyScoreDenominator > 0),
        assert(maxPrimaryCards >= 0),
        assert(maxBackupCards >= 0),
        assert(vacancyUnknownThresholdSeconds >= 0),
        assert(detourThresholdSeconds >= 0),
        assert(detourPenaltyPerMinute >= 0),
        assert(scarcityExpandMultiplier > 1.0);

  final double wDist;
  final double wVac;
  final double dMaxMeters;
  final double vacancyScoreDenominator;

  /// Snapshots strictly older than 7.5 minutes (450 s) degrade to unknown.
  final double vacancyUnknownThresholdSeconds;

  /// Detour threshold above fastest ETA before penalty applies (3 minutes = 180 s).
  final double detourThresholdSeconds;

  /// Penalty points deducted per minute above [detourThresholdSeconds].
  final double detourPenaltyPerMinute;

  final int maxPrimaryCards;
  final int maxBackupCards;

  int get maxTotalCards => maxPrimaryCards + maxBackupCards;

  final double perkBonusPoints;
  final double perksVerifiedThreshold;
  final double painGeneralPenaltyPoints;
  final double painChronicPenaltyPoints;
  final double crowdReportPenaltyPoints;
  final int crowdRankCapMinSources;
  final double randomJitterMaxPoints;
  final double scarcityExpandMultiplier;

  /// Remote governance config version (defaults to `'default'`).
  final String configVersion;

  /// Experiment routing arm (`'active'` or `'canary'`).
  final String experimentArm;

  /// Context overlay names applied by the backend when resolving this config.
  final List<String> appliedOverlays;

  /// Safely parses a `GET /v1/scoring/config` JSON payload (or cached JSON).
  /// Any missing field, wrong type, non-finite value, or out-of-range value
  /// falls back to the corresponding single-field default without throwing.
  factory ScoringConfig.fromRemoteJson(Map<String, dynamic> json) {
    const defaults = ScoringConfig();
    final rawWeights = json['weights'];
    final weights = <String, dynamic>{};
    if (rawWeights is Map) {
      for (final entry in rawWeights.entries) {
        weights[entry.key.toString()] = entry.value;
      }
    }

    final rawVersion = json['config_version'];
    final configVersion = rawVersion is String && rawVersion.trim().isNotEmpty
        ? rawVersion.trim()
        : defaults.configVersion;

    final rawArm = json['experiment_arm'];
    final normalizedArm =
        rawArm is String ? rawArm.trim().toLowerCase() : null;
    final experimentArm =
        normalizedArm != null && validExperimentArms.contains(normalizedArm)
            ? normalizedArm
            : defaults.experimentArm;

    final rawOverlays = json['applied_overlays'];
    final overlayList = <String>[];
    if (rawOverlays is List) {
      for (final item in rawOverlays) {
        if (item is String && item.trim().isNotEmpty) {
          overlayList.add(item.trim());
        }
      }
    }
    final appliedOverlays = overlayList.isEmpty
        ? const <String>[]
        : List<String>.unmodifiable(overlayList);

    return ScoringConfig(
      wDist: _readDouble(
        weights['w_dist'],
        fallback: defaults.wDist,
        strictlyPositive: true,
      ),
      wVac: _readDouble(
        weights['w_vac'],
        fallback: defaults.wVac,
        strictlyPositive: true,
      ),
      dMaxMeters: _readDouble(
        weights['d_max_meters'],
        fallback: defaults.dMaxMeters,
        strictlyPositive: true,
      ),
      vacancyScoreDenominator: _readDouble(
        weights['vacancy_score_denominator'],
        fallback: defaults.vacancyScoreDenominator,
        strictlyPositive: true,
      ),
      vacancyUnknownThresholdSeconds: _readDouble(
        weights['vacancy_unknown_threshold_seconds'],
        fallback: defaults.vacancyUnknownThresholdSeconds,
        strictlyPositive: true,
      ),
      detourThresholdSeconds: _readDouble(
        weights['detour_threshold_seconds'],
        fallback: defaults.detourThresholdSeconds,
        strictlyPositive: true,
      ),
      detourPenaltyPerMinute: _readDouble(
        weights['detour_penalty_per_minute'],
        fallback: defaults.detourPenaltyPerMinute,
        minValue: 0.0,
      ),
      maxPrimaryCards: _readInt(
        weights['max_primary_cards'],
        fallback: defaults.maxPrimaryCards,
        minValue: 0,
      ),
      maxBackupCards: _readInt(
        weights['max_backup_cards'],
        fallback: defaults.maxBackupCards,
        minValue: 0,
      ),
      perkBonusPoints: _readDouble(
        weights['perk_bonus_points'],
        fallback: defaults.perkBonusPoints,
        minValue: 0.0,
      ),
      perksVerifiedThreshold: _readDouble(
        weights['perks_verified_threshold'],
        fallback: defaults.perksVerifiedThreshold,
        strictlyPositive: true,
        maxValue: 1.0,
      ),
      painGeneralPenaltyPoints: _readDouble(
        weights['pain_general_penalty_points'],
        fallback: defaults.painGeneralPenaltyPoints,
        minValue: 0.0,
      ),
      painChronicPenaltyPoints: _readDouble(
        weights['chronic_blocked_penalty_points'],
        fallback: defaults.painChronicPenaltyPoints,
        minValue: 0.0,
      ),
      crowdReportPenaltyPoints: _readDouble(
        weights['crowd_report_single_penalty'],
        fallback: defaults.crowdReportPenaltyPoints,
        minValue: 0.0,
      ),
      crowdRankCapMinSources: _readInt(
        weights['crowd_rank_cap_min_sources'],
        fallback: defaults.crowdRankCapMinSources,
        minValue: 1,
      ),
      randomJitterMaxPoints: _readDouble(
        weights['random_jitter_max_points'],
        fallback: defaults.randomJitterMaxPoints,
        minValue: 0.0,
      ),
      scarcityExpandMultiplier: _readDouble(
        weights['scarcity_expand_multiplier'],
        fallback: defaults.scarcityExpandMultiplier,
        strictlyGreaterThan: 1.0,
      ),
      configVersion: configVersion,
      experimentArm: experimentArm,
      appliedOverlays: appliedOverlays,
    );
  }

  /// Restores a [ScoringConfig] previously serialized with [toCacheJson].
  factory ScoringConfig.fromCacheJson(Map<String, dynamic> json) =>
      ScoringConfig.fromRemoteJson(json);

  /// Serializes this configuration for local cache storage (lossless round-trip).
  Map<String, dynamic> toCacheJson() => <String, dynamic>{
        'config_version': configVersion,
        'experiment_arm': experimentArm,
        'applied_overlays': List<String>.from(appliedOverlays),
        'weights': <String, dynamic>{
          'w_dist': wDist,
          'w_vac': wVac,
          'd_max_meters': dMaxMeters,
          'vacancy_score_denominator': vacancyScoreDenominator,
          'vacancy_unknown_threshold_seconds': vacancyUnknownThresholdSeconds,
          'detour_threshold_seconds': detourThresholdSeconds,
          'detour_penalty_per_minute': detourPenaltyPerMinute,
          'max_primary_cards': maxPrimaryCards,
          'max_backup_cards': maxBackupCards,
          'perk_bonus_points': perkBonusPoints,
          'perks_verified_threshold': perksVerifiedThreshold,
          'pain_general_penalty_points': painGeneralPenaltyPoints,
          'chronic_blocked_penalty_points': painChronicPenaltyPoints,
          'crowd_report_single_penalty': crowdReportPenaltyPoints,
          'crowd_rank_cap_min_sources': crowdRankCapMinSources,
          'random_jitter_max_points': randomJitterMaxPoints,
          'scarcity_expand_multiplier': scarcityExpandMultiplier,
        },
      };

  ScoringConfig copyWith({
    double? wDist,
    double? wVac,
    double? dMaxMeters,
    double? vacancyScoreDenominator,
    double? vacancyUnknownThresholdSeconds,
    double? detourThresholdSeconds,
    double? detourPenaltyPerMinute,
    int? maxPrimaryCards,
    int? maxBackupCards,
    double? perkBonusPoints,
    double? perksVerifiedThreshold,
    double? painGeneralPenaltyPoints,
    double? painChronicPenaltyPoints,
    double? crowdReportPenaltyPoints,
    int? crowdRankCapMinSources,
    double? randomJitterMaxPoints,
    double? scarcityExpandMultiplier,
    String? configVersion,
    String? experimentArm,
    List<String>? appliedOverlays,
  }) {
    return ScoringConfig(
      wDist: wDist ?? this.wDist,
      wVac: wVac ?? this.wVac,
      dMaxMeters: dMaxMeters ?? this.dMaxMeters,
      vacancyScoreDenominator:
          vacancyScoreDenominator ?? this.vacancyScoreDenominator,
      vacancyUnknownThresholdSeconds:
          vacancyUnknownThresholdSeconds ?? this.vacancyUnknownThresholdSeconds,
      detourThresholdSeconds:
          detourThresholdSeconds ?? this.detourThresholdSeconds,
      detourPenaltyPerMinute:
          detourPenaltyPerMinute ?? this.detourPenaltyPerMinute,
      maxPrimaryCards: maxPrimaryCards ?? this.maxPrimaryCards,
      maxBackupCards: maxBackupCards ?? this.maxBackupCards,
      perkBonusPoints: perkBonusPoints ?? this.perkBonusPoints,
      perksVerifiedThreshold:
          perksVerifiedThreshold ?? this.perksVerifiedThreshold,
      painGeneralPenaltyPoints:
          painGeneralPenaltyPoints ?? this.painGeneralPenaltyPoints,
      painChronicPenaltyPoints:
          painChronicPenaltyPoints ?? this.painChronicPenaltyPoints,
      crowdReportPenaltyPoints:
          crowdReportPenaltyPoints ?? this.crowdReportPenaltyPoints,
      crowdRankCapMinSources:
          crowdRankCapMinSources ?? this.crowdRankCapMinSources,
      randomJitterMaxPoints:
          randomJitterMaxPoints ?? this.randomJitterMaxPoints,
      scarcityExpandMultiplier:
          scarcityExpandMultiplier ?? this.scarcityExpandMultiplier,
      configVersion: configVersion ?? this.configVersion,
      experimentArm: experimentArm ?? this.experimentArm,
      appliedOverlays: appliedOverlays != null
          ? List<String>.unmodifiable(appliedOverlays)
          : this.appliedOverlays,
    );
  }

  static double _readDouble(
    Object? raw, {
    required double fallback,
    bool strictlyPositive = false,
    double? strictlyGreaterThan,
    double? minValue,
    double? maxValue,
  }) {
    if (raw is! num) return fallback;
    final value = raw.toDouble();
    if (!value.isFinite) return fallback;
    if (strictlyPositive && value <= 0) return fallback;
    if (strictlyGreaterThan != null && value <= strictlyGreaterThan) {
      return fallback;
    }
    if (minValue != null && value < minValue) return fallback;
    if (maxValue != null && value > maxValue) return fallback;
    return value;
  }

  static int _readInt(
    Object? raw, {
    required int fallback,
    required int minValue,
  }) {
    final int value;
    if (raw is int) {
      value = raw;
    } else if (raw is double && raw.isFinite && raw % 1 == 0) {
      value = raw.toInt();
    } else {
      return fallback;
    }
    if (value < minValue) return fallback;
    return value;
  }
}
