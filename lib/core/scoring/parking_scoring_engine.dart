import 'dart:math';

import '../preferences/preference_manager.dart' show DriverPreference;
import 'hk_geo.dart';
import 'scoring_config.dart';
import 'scoring_models.dart';

class VacancyEvaluation {
  const VacancyEvaluation({
    required this.tier,
    required this.effectiveVacancies,
    required this.vacancyUnknown,
  });

  final CandidateTier tier;
  final int? effectiveVacancies;
  final bool vacancyUnknown;
}

class EvaluatedCandidate {
  const EvaluatedCandidate({
    required this.candidate,
    required this.distanceToDestMeters,
    required this.vacancy,
  });

  final ScoringCandidate candidate;
  final double distanceToDestMeters;
  final VacancyEvaluation vacancy;
}

/// Pure client-side parking recommendation scoring and filtering engine (DEC-026).
class ParkingScoringEngine {
  const ParkingScoringEngine({this.config = const ScoringConfig()});

  final ScoringConfig config;

  /// Step 1: Coarse geographic filter around final destination, cross-harbour
  /// exclusion, and preference-based facility filter.
  List<({ScoringCandidate candidate, double distanceToDestMeters})>
      coarseFilter(
    List<ScoringCandidate> candidates,
    ScoringRequest request,
  ) {
    final effectiveRadius = request.searchRadiusMeters ?? config.dMaxMeters;
    final filtered =
        <({ScoringCandidate candidate, double distanceToDestMeters})>[];

    for (final candidate in candidates) {
      if (request.preference == DriverPreference.indoorOnly &&
          candidate.facilityType == ParkingFacilityType.meter) {
        continue;
      }
      if (request.destRegion.isCrossHarbourWith(candidate.region)) {
        continue;
      }
      final distanceM = GeoUtils.haversineMeters(
        request.destLat,
        request.destLng,
        candidate.lat,
        candidate.lng,
      );
      if (distanceM > effectiveRadius) {
        continue;
      }
      filtered.add((candidate: candidate, distanceToDestMeters: distanceM));
    }

    return filtered;
  }

  /// Step 2: Evaluate vacancy validity using the 7.5-minute (450 s) unknown rule.
  /// Returns `null` when the candidate must be completely excluded (closed,
  /// not-for-use, or fresh complete official 0 vacancies).
  VacancyEvaluation? evaluateVacancy(
    ScoringCandidate candidate,
    DateTime now,
  ) {
    if (!candidate.isOpen ||
        candidate.vacancyStatus == CandidateVacancyStatus.closed ||
        candidate.vacancyStatus == CandidateVacancyStatus.notForUse) {
      return null;
    }

    final thresholdMs = (config.vacancyUnknownThresholdSeconds * 1000).round();
    final bool expired;
    if (candidate.lastSnapshotSuccessAt == null) {
      expired = true;
    } else {
      final snapshotAgeMs = max(
        0,
        now.difference(candidate.lastSnapshotSuccessAt!).inMilliseconds,
      );
      final recordAgeMs = candidate.recordUpdatedAt == null
          ? 0
          : max(
              0,
              now.difference(candidate.recordUpdatedAt!).inMilliseconds,
            );
      final ageMs = max(snapshotAgeMs, recordAgeMs);
      expired = ageMs > thresholdMs;
    }

    final isUnknown = expired ||
        candidate.sourceStatus != VacancySourceStatus.ok ||
        candidate.vacancyStatus != CandidateVacancyStatus.count ||
        candidate.officialVacancies == null ||
        candidate.officialVacancies! < 0;

    if (isUnknown) {
      return const VacancyEvaluation(
        tier: CandidateTier.backupUnknown,
        effectiveVacancies: null,
        vacancyUnknown: true,
      );
    }

    if (candidate.officialVacancies == 0) {
      // Fresh, complete official 0 -> genuinely full; exclude from primary & backup.
      return null;
    }

    final safeLocks = max<int>(0, candidate.activeLocks);
    final effectiveVacancies = candidate.officialVacancies! - safeLocks;
    final CandidateTier tier;
    if (effectiveVacancies > 0) {
      tier = CandidateTier.primary;
    } else if (effectiveVacancies == 0) {
      tier = CandidateTier.backupZero;
    } else {
      tier = CandidateTier.backupNegative;
    }

    return VacancyEvaluation(
      tier: tier,
      effectiveVacancies: effectiveVacancies,
      vacancyUnknown: false,
    );
  }

  /// Distance score using strictly carpark-to-final-destination distance.
  double computeDistanceScore(
    double distanceToDestMeters, {
    double? dMaxMeters,
  }) {
    final maxDist = dMaxMeters ?? config.dMaxMeters;
    final ratio = (distanceToDestMeters / maxDist).clamp(0.0, 1.0);
    return config.wDist * (1.0 - ratio);
  }

  /// Detour penalty (identical for indoor carparks and roadside meters).
  double computeDetourPenalty(
    double? etaSeconds,
    double? fastestEtaSeconds,
  ) {
    if (etaSeconds == null || fastestEtaSeconds == null || etaSeconds < 0) {
      return 0.0;
    }
    final excessSeconds =
        (etaSeconds - fastestEtaSeconds) - config.detourThresholdSeconds;
    if (excessSeconds <= 0) {
      return 0.0;
    }
    return (excessSeconds / 60.0) * config.detourPenaltyPerMinute;
  }

  /// Resolves `T_fastest` baseline:
  /// uses primary candidates (`effectiveVacancies > 0`) when any have a valid ETA,
  /// otherwise falls back to eligible backup candidates with a valid ETA.
  double? resolveFastestEtaSeconds(List<EvaluatedCandidate> eligible) {
    final primaryEtas = <double>[];
    final backupEtas = <double>[];

    for (final item in eligible) {
      final eta = item.candidate.etaSeconds;
      if (eta == null || eta < 0) {
        continue;
      }
      if (item.vacancy.tier == CandidateTier.primary) {
        primaryEtas.add(eta);
      } else {
        backupEtas.add(eta);
      }
    }

    if (primaryEtas.isNotEmpty) {
      return primaryEtas.reduce(min);
    }
    if (backupEtas.isNotEmpty) {
      return backupEtas.reduce(min);
    }
    return null;
  }

  /// Stage-2 helper: returns candidates that require route ETA queries.
  /// No 3/5/7 cap is placed on primary candidates; backups are included only
  /// when fewer than [ScoringConfig.maxTotalCards] primary candidates exist.
  List<ScoringCandidate> selectEtaTargets(
    List<ScoringCandidate> candidates,
    ScoringRequest request,
  ) {
    final effectiveRadius = request.searchRadiusMeters ?? config.dMaxMeters;
    final eligible = _filterAndEvaluate(candidates, request);
    final prelimScored = eligible
        .map(
          (item) => _scoreItem(
            item: item,
            now: request.now,
            effectiveRadius: effectiveRadius,
            fastestEtaSeconds: null,
          ),
        )
        .toList();

    final primary = _sortGroup(
      prelimScored.where((c) => c.tier == CandidateTier.primary).toList(),
      request.preference,
    );

    if (primary.length >= config.maxTotalCards) {
      return primary.map((c) => c.candidate).toList();
    }

    final remainingSlots = config.maxTotalCards - primary.length;
    final orderedBackups = _buildOrderedBackupPool(
      prelimScored.where((c) => c.tier != CandidateTier.primary).toList(),
      request.preference,
    );

    return [
      ...primary.map((c) => c.candidate),
      ...orderedBackups.take(remainingSlots).map((c) => c.candidate),
    ];
  }

  /// Full scoring, tiering, and card-selection pipeline.
  ScoringResult recommend(
    List<ScoringCandidate> candidates,
    ScoringRequest request,
  ) {
    final effectiveRadius = request.searchRadiusMeters ?? config.dMaxMeters;
    final eligible = _filterAndEvaluate(candidates, request);
    final fastestEtaSeconds = resolveFastestEtaSeconds(eligible);

    final scored = eligible
        .map(
          (item) => _scoreItem(
            item: item,
            now: request.now,
            effectiveRadius: effectiveRadius,
            fastestEtaSeconds: fastestEtaSeconds,
          ),
        )
        .toList();

    final primary = _sortGroup(
      scored.where((c) => c.tier == CandidateTier.primary).toList(),
      request.preference,
    );

    final List<ScoredCandidate> selected;
    final bool backupTriggered;
    if (primary.length >= config.maxTotalCards) {
      selected = primary.take(config.maxTotalCards).toList();
      backupTriggered = false;
    } else {
      final orderedBackups = _buildOrderedBackupPool(
        scored.where((c) => c.tier != CandidateTier.primary).toList(),
        request.preference,
      );
      final remainingSlots = config.maxTotalCards - primary.length;
      final usedBackup = orderedBackups.take(remainingSlots).toList();
      selected = [...primary, ...usedBackup];
      backupTriggered = usedBackup.isNotEmpty;
    }

    final primaryCards = selected.take(config.maxPrimaryCards).toList();
    final backupCards = selected.length > config.maxPrimaryCards
        ? selected.sublist(config.maxPrimaryCards)
        : const <ScoredCandidate>[];

    final allTightBackupOnly = primary.isEmpty && selected.isNotEmpty;
    final needsExpansionPrompt = selected.isEmpty && !request.alreadyExpanded;

    return ScoringResult(
      primaryCards: primaryCards,
      backupCards: backupCards,
      primaryPoolCount: primary.length,
      backupTriggered: backupTriggered,
      allTightBackupOnly: allTightBackupOnly,
      needsExpansionPrompt: needsExpansionPrompt,
      fastestEtaSeconds: fastestEtaSeconds,
      effectiveSearchRadiusMeters: effectiveRadius,
      recommendedExpandedRadiusMeters: needsExpansionPrompt
          ? effectiveRadius * config.scarcityExpandMultiplier
          : null,
    );
  }

  /// Enforces `crowd_rank_capped`: a rank-capped card may not rank before the
  /// first unreported card inside the same pool.
  static List<ScoredCandidate> applyRankCap(List<ScoredCandidate> cards) {
    final firstUnreported = cards.indexWhere((c) => !c.crowdRankCapped);
    if (firstUnreported <= 0) {
      return cards;
    }
    return [
      cards[firstUnreported],
      ...cards.sublist(0, firstUnreported),
      ...cards.sublist(firstUnreported + 1),
    ];
  }

  List<EvaluatedCandidate> _filterAndEvaluate(
    List<ScoringCandidate> candidates,
    ScoringRequest request,
  ) {
    final coarse = coarseFilter(candidates, request);
    final eligible = <EvaluatedCandidate>[];
    for (final entry in coarse) {
      final vacancy = evaluateVacancy(entry.candidate, request.now);
      if (vacancy == null) {
        continue;
      }
      eligible.add(
        EvaluatedCandidate(
          candidate: entry.candidate,
          distanceToDestMeters: entry.distanceToDestMeters,
          vacancy: vacancy,
        ),
      );
    }
    return eligible;
  }

  ScoredCandidate _scoreItem({
    required EvaluatedCandidate item,
    required DateTime now,
    required double effectiveRadius,
    required double? fastestEtaSeconds,
  }) {
    final candidate = item.candidate;
    final vacancy = item.vacancy;

    final distanceScore = computeDistanceScore(
      item.distanceToDestMeters,
      dMaxMeters: effectiveRadius,
    );
    final vacancyScore = vacancy.vacancyUnknown
        ? 0.0
        : config.wVac *
            min(vacancy.effectiveVacancies! / config.vacancyScoreDenominator, 1.0);

    final perk = candidate.perk;
    final perkBonus = (perk != null &&
            perk.isActiveAt(now) &&
            perk.confidence >= config.perksVerifiedThreshold)
        ? config.perkBonusPoints
        : 0.0;

    final pain = candidate.pain;
    final double painPenalty;
    if (pain != null && pain.isActiveAt(now)) {
      painPenalty = pain.severity == PainSeverity.chronic
          ? config.painChronicPenaltyPoints
          : config.painGeneralPenaltyPoints;
    } else {
      painPenalty = 0.0;
    }

    final crowd = candidate.crowdReport;
    final crowdWarning = crowd != null && crowd.isActiveAt(now);
    final crowdPenalty = crowdWarning ? config.crowdReportPenaltyPoints : 0.0;
    final crowdRankCapped = crowd != null &&
        crowd.isRankCappedAt(now, minSources: config.crowdRankCapMinSources);

    final detourPenalty = computeDetourPenalty(
      candidate.etaSeconds,
      fastestEtaSeconds,
    );
    final jitter = candidate.jitter.clamp(0.0, config.randomJitterMaxPoints);

    return ScoredCandidate(
      candidate: candidate,
      distanceToDestMeters: item.distanceToDestMeters,
      tier: vacancy.tier,
      effectiveVacancies: vacancy.effectiveVacancies,
      vacancyUnknown: vacancy.vacancyUnknown,
      crowdWarning: crowdWarning,
      crowdRankCapped: crowdRankCapped,
      breakdown: ScoreBreakdown(
        distanceScore: distanceScore,
        vacancyScore: vacancyScore,
        perkBonus: perkBonus,
        painPenalty: painPenalty,
        crowdPenalty: crowdPenalty,
        detourPenalty: detourPenalty,
        jitter: jitter,
      ),
    );
  }

  List<ScoredCandidate> _buildOrderedBackupPool(
    List<ScoredCandidate> backups,
    DriverPreference preference,
  ) {
    final zeros = _sortGroup(
      backups.where((c) => c.tier == CandidateTier.backupZero).toList(),
      preference,
    );

    final negativesByVacancy = <int, List<ScoredCandidate>>{};
    for (final candidate
        in backups.where((c) => c.tier == CandidateTier.backupNegative)) {
      final key = candidate.effectiveVacancies!;
      negativesByVacancy.putIfAbsent(key, () => []).add(candidate);
    }
    final negativeKeys = negativesByVacancy.keys.toList()
      ..sort((a, b) => b.compareTo(a)); // -1 before -2 before -3
    final negatives = <ScoredCandidate>[
      for (final key in negativeKeys)
        ..._sortGroup(negativesByVacancy[key]!, preference),
    ];

    final unknowns = _sortGroup(
      backups.where((c) => c.tier == CandidateTier.backupUnknown).toList(),
      preference,
    );

    return [...zeros, ...negatives, ...unknowns];
  }

  List<ScoredCandidate> _sortGroup(
    List<ScoredCandidate> items,
    DriverPreference preference,
  ) {
    if (items.length <= 1) {
      return items;
    }
    final sorted = List<ScoredCandidate>.of(items)
      ..sort((a, b) => _compareScored(a, b, preference));
    return applyRankCap(sorted);
  }

  static int _compareScored(
    ScoredCandidate a,
    ScoredCandidate b,
    DriverPreference preference,
  ) {
    if (preference == DriverPreference.metersFocus) {
      final aMeter = a.candidate.facilityType == ParkingFacilityType.meter;
      final bMeter = b.candidate.facilityType == ParkingFacilityType.meter;
      if (aMeter != bMeter) {
        return aMeter ? -1 : 1;
      }
    }

    final scoreCmp = b.totalScore.compareTo(a.totalScore);
    if (scoreCmp != 0) return scoreCmp;

    final distCmp = a.distanceToDestMeters.compareTo(b.distanceToDestMeters);
    if (distCmp != 0) return distCmp;

    final vacCmp = (b.effectiveVacancies ?? -1000000)
        .compareTo(a.effectiveVacancies ?? -1000000);
    if (vacCmp != 0) return vacCmp;

    return a.candidate.carparkId.compareTo(b.candidate.carparkId);
  }
}
