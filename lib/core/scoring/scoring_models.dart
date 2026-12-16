import '../preferences/preference_manager.dart' show DriverPreference;
import 'hk_geo.dart';

enum ParkingFacilityType {
  indoor,
  meter;

  static ParkingFacilityType fromWire(String raw) {
    final upper = raw.trim().toUpperCase();
    if (upper == 'METER' || upper == 'METERS') {
      return ParkingFacilityType.meter;
    }
    return ParkingFacilityType.indoor;
  }
}

enum VacancySourceStatus { ok, degraded, failed, invalid }

enum CandidateVacancyStatus {
  count,
  noCount,
  sourceStale,
  closed,
  notForUse,
  unknown,
}

enum PainSeverity { general, chronic }

enum CandidateTier {
  primary,
  backupZero,
  backupNegative,
  backupUnknown,
}

class PerkSignal {
  const PerkSignal({
    required this.confidence,
    required this.observedAt,
    required this.expiresAt,
  });

  final double confidence;
  final DateTime observedAt;
  final DateTime expiresAt;

  bool isActiveAt(DateTime now) =>
      !now.isBefore(observedAt) && now.isBefore(expiresAt);
}

class PainSignal {
  const PainSignal({
    required this.severity,
    required this.observedAt,
    required this.expiresAt,
  });

  final PainSeverity severity;
  final DateTime observedAt;
  final DateTime expiresAt;

  bool isActiveAt(DateTime now) =>
      !now.isBefore(observedAt) && now.isBefore(expiresAt);
}

class CrowdReportSignal {
  const CrowdReportSignal({
    this.independentReportSources = 0,
    this.windowExpiresAt,
    this.explicitWarning = false,
    this.explicitRankCapped = false,
  });

  final int independentReportSources;
  final DateTime? windowExpiresAt;
  final bool explicitWarning;
  final bool explicitRankCapped;

  bool isActiveAt(DateTime now) {
    final expires = windowExpiresAt;
    if (expires == null || !expires.isAfter(now)) {
      return false;
    }
    return independentReportSources >= 1 || explicitWarning;
  }

  bool isRankCappedAt(DateTime now, {int minSources = 2}) {
    if (!isActiveAt(now)) {
      return false;
    }
    return independentReportSources >= minSources || explicitRankCapped;
  }
}

class ScoringCandidate {
  const ScoringCandidate({
    required this.carparkId,
    required this.name,
    this.facilityType = ParkingFacilityType.indoor,
    required this.lat,
    required this.lng,
    this.region = HkRegion.unknown,
    this.isOpen = true,
    this.officialVacancies,
    this.vacancyStatus = CandidateVacancyStatus.count,
    this.sourceStatus = VacancySourceStatus.ok,
    this.lastSnapshotSuccessAt,
    this.recordUpdatedAt,
    this.activeLocks = 0,
    this.etaSeconds,
    this.perk,
    this.pain,
    this.crowdReport,
    this.jitter = 0.0,
  });

  final String carparkId;
  final String name;
  final ParkingFacilityType facilityType;
  final double lat;
  final double lng;
  final HkRegion region;
  final bool isOpen;
  final int? officialVacancies;
  final CandidateVacancyStatus vacancyStatus;
  final VacancySourceStatus sourceStatus;
  final DateTime? lastSnapshotSuccessAt;
  final DateTime? recordUpdatedAt;
  final int activeLocks;

  /// Travel time from driver's current position to this facility entrance (seconds).
  final double? etaSeconds;

  final PerkSignal? perk;
  final PainSignal? pain;
  final CrowdReportSignal? crowdReport;
  final double jitter;
}

class ScoringRequest {
  const ScoringRequest({
    required this.destLat,
    required this.destLng,
    this.destRegion = HkRegion.unknown,
    required this.now,
    this.preference = DriverPreference.smartHybrid,
    this.searchRadiusMeters,
    this.alreadyExpanded = false,
  });

  final double destLat;
  final double destLng;
  final HkRegion destRegion;
  final DateTime now;
  final DriverPreference preference;
  final double? searchRadiusMeters;
  final bool alreadyExpanded;
}

class ScoreBreakdown {
  const ScoreBreakdown({
    required this.distanceScore,
    required this.vacancyScore,
    required this.perkBonus,
    required this.painPenalty,
    required this.crowdPenalty,
    required this.detourPenalty,
    required this.jitter,
  });

  final double distanceScore;
  final double vacancyScore;
  final double perkBonus;
  final double painPenalty;
  final double crowdPenalty;
  final double detourPenalty;
  final double jitter;

  double get totalScore =>
      distanceScore +
      vacancyScore +
      perkBonus -
      painPenalty -
      crowdPenalty +
      jitter -
      detourPenalty;
}

class ScoredCandidate {
  const ScoredCandidate({
    required this.candidate,
    required this.distanceToDestMeters,
    required this.tier,
    required this.effectiveVacancies,
    required this.vacancyUnknown,
    required this.crowdWarning,
    required this.crowdRankCapped,
    required this.breakdown,
  });

  final ScoringCandidate candidate;
  final double distanceToDestMeters;
  final CandidateTier tier;
  final int? effectiveVacancies;
  final bool vacancyUnknown;
  final bool crowdWarning;
  final bool crowdRankCapped;
  final ScoreBreakdown breakdown;

  bool get isBackupFill => tier != CandidateTier.primary;
  double get totalScore => breakdown.totalScore;
}

class ScoringResult {
  const ScoringResult({
    required this.primaryCards,
    required this.backupCards,
    required this.primaryPoolCount,
    required this.backupTriggered,
    required this.allTightBackupOnly,
    required this.needsExpansionPrompt,
    required this.fastestEtaSeconds,
    required this.effectiveSearchRadiusMeters,
    this.recommendedExpandedRadiusMeters,
  });

  final List<ScoredCandidate> primaryCards;
  final List<ScoredCandidate> backupCards;
  final int primaryPoolCount;
  final bool backupTriggered;
  final bool allTightBackupOnly;
  final bool needsExpansionPrompt;
  final double? fastestEtaSeconds;
  final double effectiveSearchRadiusMeters;
  final double? recommendedExpandedRadiusMeters;

  List<ScoredCandidate> get allCards => [...primaryCards, ...backupCards];
}
