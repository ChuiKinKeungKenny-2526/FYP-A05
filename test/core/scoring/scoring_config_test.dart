import 'package:copilot/core/scoring/scoring_config.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('ScoringConfig defaults & copyWith', () {
    test('defaults include configVersion, experimentArm, and empty appliedOverlays', () {
      const cfg = ScoringConfig();
      expect(cfg.configVersion, 'default');
      expect(cfg.experimentArm, 'active');
      expect(cfg.appliedOverlays, isEmpty);
    });

    test('copyWith updates tracking fields and protects appliedOverlays immutability', () {
      final overlays = <String>['mongkok_rain'];
      final updated = const ScoringConfig().copyWith(
        configVersion: 'v4',
        experimentArm: 'canary',
        appliedOverlays: overlays,
        wDist: 65.0,
      );
      overlays.add('mutated');

      expect(updated.configVersion, 'v4');
      expect(updated.experimentArm, 'canary');
      expect(updated.appliedOverlays, ['mongkok_rain']);
      expect(updated.wDist, 65.0);
      expect(() => updated.appliedOverlays.add('x'), throwsUnsupportedError);
    });
  });

  group('ScoringConfig.fromRemoteJson', () {
    test('parses complete active payload with all 13 snake_case weights', () {
      final cfg = ScoringConfig.fromRemoteJson({
        'config_version': 'v12',
        'experiment_arm': 'active',
        'applied_overlays': ['district:mk', 'weather:rain'],
        'weights': {
          'w_dist': 60,
          'w_vac': 35.5,
          'd_max_meters': 1800,
          'vacancy_score_denominator': 20.0,
          'perk_bonus_points': 18.0,
          'perks_verified_threshold': 0.85,
          'pain_general_penalty_points': 22.0,
          'chronic_blocked_penalty_points': 45.0,
          'crowd_report_single_penalty': 50.0,
          'random_jitter_max_points': 4.0,
          'detour_threshold_seconds': 240.0,
          'detour_penalty_per_minute': 6.5,
          'vacancy_unknown_threshold_seconds': 600.0,
        },
      });

      expect(cfg.configVersion, 'v12');
      expect(cfg.experimentArm, 'active');
      expect(cfg.appliedOverlays, ['district:mk', 'weather:rain']);
      expect(cfg.wDist, 60.0);
      expect(cfg.wVac, 35.5);
      expect(cfg.dMaxMeters, 1800.0);
      expect(cfg.vacancyScoreDenominator, 20.0);
      expect(cfg.perkBonusPoints, 18.0);
      expect(cfg.perksVerifiedThreshold, 0.85);
      expect(cfg.painGeneralPenaltyPoints, 22.0);
      expect(cfg.painChronicPenaltyPoints, 45.0);
      expect(cfg.crowdReportPenaltyPoints, 50.0);
      expect(cfg.randomJitterMaxPoints, 4.0);
      expect(cfg.detourThresholdSeconds, 240.0);
      expect(cfg.detourPenaltyPerMinute, 6.5);
      expect(cfg.vacancyUnknownThresholdSeconds, 600.0);
    });

    test('parses canary payload and allows legitimate zero penalties/bonus/jitter', () {
      final cfg = ScoringConfig.fromRemoteJson({
        'config_version': '  v13-canary  ',
        'experiment_arm': ' CANARY ',
        'applied_overlays': ['night_mode', '', 123, '  ', 'weekend'],
        'weights': {
          'w_dist': 55.0,
          'w_vac': 45.0,
          'perk_bonus_points': 0,
          'pain_general_penalty_points': 0,
          'chronic_blocked_penalty_points': 0,
          'crowd_report_single_penalty': 0,
          'random_jitter_max_points': 0,
          'detour_penalty_per_minute': 0,
        },
      });

      expect(cfg.configVersion, 'v13-canary');
      expect(cfg.experimentArm, 'canary');
      expect(cfg.appliedOverlays, ['night_mode', 'weekend']);
      expect(cfg.wDist, 55.0);
      expect(cfg.wVac, 45.0);
      expect(cfg.perkBonusPoints, 0.0);
      expect(cfg.painGeneralPenaltyPoints, 0.0);
      expect(cfg.painChronicPenaltyPoints, 0.0);
      expect(cfg.crowdReportPenaltyPoints, 0.0);
      expect(cfg.randomJitterMaxPoints, 0.0);
      expect(cfg.detourPenaltyPerMinute, 0.0);
    });

    test('falls back to defaults when fields or weights map are missing', () {
      const defaults = ScoringConfig();
      final empty = ScoringConfig.fromRemoteJson(const {});
      final badWeights = ScoringConfig.fromRemoteJson({
        'config_version': 'v2',
        'experiment_arm': 'shadow',
        'applied_overlays': 'not-a-list',
        'weights': 'not-a-map',
      });

      expect(empty.configVersion, defaults.configVersion);
      expect(empty.experimentArm, defaults.experimentArm);
      expect(empty.appliedOverlays, isEmpty);
      expect(empty.wDist, defaults.wDist);
      expect(empty.dMaxMeters, defaults.dMaxMeters);
      expect(empty.vacancyScoreDenominator, defaults.vacancyScoreDenominator);
      expect(empty.vacancyUnknownThresholdSeconds, defaults.vacancyUnknownThresholdSeconds);
      expect(empty.detourThresholdSeconds, defaults.detourThresholdSeconds);

      expect(badWeights.configVersion, 'v2');
      expect(badWeights.experimentArm, 'active');
      expect(badWeights.appliedOverlays, isEmpty);
      expect(badWeights.wDist, defaults.wDist);
    });

    test('rejects extreme, non-finite, <=0, and wrong-typed values per field without asserting', () {
      const defaults = ScoringConfig();
      final cfg = ScoringConfig.fromRemoteJson({
        'config_version': '   ',
        'experiment_arm': 42,
        'weights': {
          'w_dist': -10,
          'w_vac': 0,
          'd_max_meters': 0,
          'vacancy_score_denominator': double.nan,
          'vacancy_unknown_threshold_seconds': -1,
          'detour_threshold_seconds': 0,
          'detour_penalty_per_minute': double.infinity,
          'max_primary_cards': -2,
          'max_backup_cards': 1.5,
          'perk_bonus_points': -5.0,
          'perks_verified_threshold': 1.2,
          'pain_general_penalty_points': '25',
          'chronic_blocked_penalty_points': true,
          'crowd_report_single_penalty': double.negativeInfinity,
          'crowd_rank_cap_min_sources': 0,
          'random_jitter_max_points': -0.1,
          'scarcity_expand_multiplier': 1.0,
        },
      });

      expect(cfg.configVersion, defaults.configVersion);
      expect(cfg.experimentArm, defaults.experimentArm);
      expect(cfg.wDist, defaults.wDist);
      expect(cfg.wVac, defaults.wVac);
      expect(cfg.dMaxMeters, defaults.dMaxMeters);
      expect(cfg.vacancyScoreDenominator, defaults.vacancyScoreDenominator);
      expect(cfg.vacancyUnknownThresholdSeconds, defaults.vacancyUnknownThresholdSeconds);
      expect(cfg.detourThresholdSeconds, defaults.detourThresholdSeconds);
      expect(cfg.detourPenaltyPerMinute, defaults.detourPenaltyPerMinute);
      expect(cfg.maxPrimaryCards, defaults.maxPrimaryCards);
      expect(cfg.maxBackupCards, defaults.maxBackupCards);
      expect(cfg.perkBonusPoints, defaults.perkBonusPoints);
      expect(cfg.perksVerifiedThreshold, defaults.perksVerifiedThreshold);
      expect(cfg.painGeneralPenaltyPoints, defaults.painGeneralPenaltyPoints);
      expect(cfg.painChronicPenaltyPoints, defaults.painChronicPenaltyPoints);
      expect(cfg.crowdReportPenaltyPoints, defaults.crowdReportPenaltyPoints);
      expect(cfg.crowdRankCapMinSources, defaults.crowdRankCapMinSources);
      expect(cfg.randomJitterMaxPoints, defaults.randomJitterMaxPoints);
      expect(cfg.scarcityExpandMultiplier, defaults.scarcityExpandMultiplier);
    });

    test('preserves valid sibling fields when one field is invalid', () {
      const defaults = ScoringConfig();
      final cfg = ScoringConfig.fromRemoteJson({
        'config_version': 'v7',
        'experiment_arm': 'active',
        'weights': {
          'w_dist': 72.5,
          'd_max_meters': -500,
          'detour_penalty_per_minute': 9.0,
        },
      });

      expect(cfg.configVersion, 'v7');
      expect(cfg.wDist, 72.5);
      expect(cfg.dMaxMeters, defaults.dMaxMeters);
      expect(cfg.detourPenaltyPerMinute, 9.0);
    });
  });

  group('ScoringConfig cache serialization', () {
    test('toCacheJson and fromCacheJson round-trip all fields losslessly', () {
      const original = ScoringConfig(
        wDist: 62.0,
        wVac: 38.0,
        dMaxMeters: 1750.0,
        vacancyScoreDenominator: 18.0,
        vacancyUnknownThresholdSeconds: 510.0,
        detourThresholdSeconds: 210.0,
        detourPenaltyPerMinute: 7.5,
        maxPrimaryCards: 4,
        maxBackupCards: 1,
        perkBonusPoints: 12.0,
        perksVerifiedThreshold: 0.9,
        painGeneralPenaltyPoints: 18.0,
        painChronicPenaltyPoints: 35.0,
        crowdReportPenaltyPoints: 42.0,
        crowdRankCapMinSources: 3,
        randomJitterMaxPoints: 3.5,
        scarcityExpandMultiplier: 2.5,
        configVersion: 'v9',
        experimentArm: 'canary',
        appliedOverlays: ['zone:central', 'weather:typhoon'],
      );

      final restored = ScoringConfig.fromCacheJson(original.toCacheJson());
      expect(restored.wDist, original.wDist);
      expect(restored.wVac, original.wVac);
      expect(restored.dMaxMeters, original.dMaxMeters);
      expect(restored.vacancyScoreDenominator, original.vacancyScoreDenominator);
      expect(restored.vacancyUnknownThresholdSeconds, original.vacancyUnknownThresholdSeconds);
      expect(restored.detourThresholdSeconds, original.detourThresholdSeconds);
      expect(restored.detourPenaltyPerMinute, original.detourPenaltyPerMinute);
      expect(restored.maxPrimaryCards, original.maxPrimaryCards);
      expect(restored.maxBackupCards, original.maxBackupCards);
      expect(restored.perkBonusPoints, original.perkBonusPoints);
      expect(restored.perksVerifiedThreshold, original.perksVerifiedThreshold);
      expect(restored.painGeneralPenaltyPoints, original.painGeneralPenaltyPoints);
      expect(restored.painChronicPenaltyPoints, original.painChronicPenaltyPoints);
      expect(restored.crowdReportPenaltyPoints, original.crowdReportPenaltyPoints);
      expect(restored.crowdRankCapMinSources, original.crowdRankCapMinSources);
      expect(restored.randomJitterMaxPoints, original.randomJitterMaxPoints);
      expect(restored.scarcityExpandMultiplier, original.scarcityExpandMultiplier);
      expect(restored.configVersion, original.configVersion);
      expect(restored.experimentArm, original.experimentArm);
      expect(restored.appliedOverlays, original.appliedOverlays);
    });
  });
}
