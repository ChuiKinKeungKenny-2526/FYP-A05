import '../constants/native_config.dart';

/// Pure Dart configuration for the client-side parking recommendation scoring
/// and filtering engine (DEC-026).
class ScoringConfig {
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
    );
  }
}
