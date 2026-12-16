import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/scoring/scoring.dart';
import 'package:flutter_test/flutter_test.dart';

final _baseNow = DateTime.utc(2026, 12, 16, 5, 0, 0);
const _destLat = 22.3000;
const _destLng = 114.1700;

/// Moves north along the same longitude by exact [meters] on a 6371 km sphere.
double _latAtNorthMeters(double meters) =>
    _destLat + (meters / GeoUtils.earthRadiusMeters) * (180.0 / 3.141592653589793);

ScoringCandidate _cand(
  String id, {
  double northMeters = 100.0,
  HkRegion region = HkRegion.kln,
  ParkingFacilityType facilityType = ParkingFacilityType.indoor,
  bool isOpen = true,
  int? officialVacancies = 10,
  CandidateVacancyStatus vacancyStatus = CandidateVacancyStatus.count,
  VacancySourceStatus sourceStatus = VacancySourceStatus.ok,
  DateTime? lastSnapshotSuccessAt,
  bool omitSnapshotTs = false,
  DateTime? recordUpdatedAt,
  int activeLocks = 0,
  double? etaSeconds,
  PerkSignal? perk,
  PainSignal? pain,
  CrowdReportSignal? crowdReport,
  double jitter = 0.0,
}) {
  return ScoringCandidate(
    carparkId: id,
    name: id,
    facilityType: facilityType,
    lat: _latAtNorthMeters(northMeters),
    lng: _destLng,
    region: region,
    isOpen: isOpen,
    officialVacancies: officialVacancies,
    vacancyStatus: vacancyStatus,
    sourceStatus: sourceStatus,
    lastSnapshotSuccessAt: omitSnapshotTs
        ? null
        : (lastSnapshotSuccessAt ?? _baseNow),
    recordUpdatedAt: recordUpdatedAt,
    activeLocks: activeLocks,
    etaSeconds: etaSeconds,
    perk: perk,
    pain: pain,
    crowdReport: crowdReport,
    jitter: jitter,
  );
}

ScoringRequest _req({
  HkRegion destRegion = HkRegion.kln,
  DriverPreference preference = DriverPreference.smartHybrid,
  double? searchRadiusMeters,
  bool alreadyExpanded = false,
}) {
  return ScoringRequest(
    destLat: _destLat,
    destLng: _destLng,
    destRegion: destRegion,
    now: _baseNow,
    preference: preference,
    searchRadiusMeters: searchRadiusMeters,
    alreadyExpanded: alreadyExpanded,
  );
}

void main() {
  const engine = ParkingScoringEngine();

  group('Coarse filter & cross-harbour exclusion', () {
    test('includes <= 1500m and excludes > 1500m', () {
      final result = engine.recommend(
        [
          _cand('AT_1500', northMeters: 1500.0, officialVacancies: 5),
          _cand('OVER_1500', northMeters: 1500.2, officialVacancies: 20),
        ],
        _req(),
      );

      expect(result.allCards.map((c) => c.candidate.carparkId), ['AT_1500']);
    });

    test('excludes cross-harbour at 1.5km AND after expansion to 3km', () {
      // Central destination (HKI) with a TST carpark (KLN) at 1400m & 2500m,
      // plus a Wan Chai carpark (HKI) at 2200m.
      final candidates = [
        _cand('KLN_NEAR', northMeters: 1400.0, region: HkRegion.kln),
        _cand('KLN_FAR', northMeters: 2500.0, region: HkRegion.kln),
        _cand('HKI_FAR', northMeters: 2200.0, region: HkRegion.hki),
        _cand('HKI_NEAR', northMeters: 800.0, region: HkRegion.hki),
      ];

      final defaultRes = engine.recommend(
        candidates,
        _req(destRegion: HkRegion.hki),
      );
      expect(
        defaultRes.allCards.map((c) => c.candidate.carparkId),
        ['HKI_NEAR'],
      );

      final expandedRes = engine.recommend(
        candidates,
        _req(
          destRegion: HkRegion.hki,
          searchRadiusMeters: 3000.0,
          alreadyExpanded: true,
        ),
      );
      expect(
        expandedRes.allCards.map((c) => c.candidate.carparkId),
        ['HKI_NEAR', 'HKI_FAR'],
      );
    });

    test('allows KLN destination with NT carpark within radius', () {
      final result = engine.recommend(
        [_cand('NT_CP', northMeters: 900.0, region: HkRegion.nt)],
        _req(destRegion: HkRegion.kln),
      );

      expect(result.allCards.map((c) => c.candidate.carparkId), ['NT_CP']);
    });

    test('w_dist uses strictly carpark-to-final-destination distance', () {
      // 300m from destination -> 50 * (1 - 300/1500) = 40.0
      // ETA is supplied separately (detour only), and does not alter distanceScore.
      final result = engine.recommend(
        [
          _cand(
            'A',
            northMeters: 300.0,
            officialVacancies: 15,
            etaSeconds: 100.0,
          ),
          _cand(
            'B',
            northMeters: 300.0,
            officialVacancies: 15,
            etaSeconds: 200.0, // within 3 min threshold -> 0 detour
          ),
        ],
        _req(),
      );

      expect(result.allCards[0].breakdown.distanceScore, closeTo(40.0, 0.05));
      expect(result.allCards[1].breakdown.distanceScore, closeTo(40.0, 0.05));
    });
  });

  group('Vacancy validity & 7.5-minute (450s) unknown rule', () {
    test('<= 450s stays valid with no old 15/25-min stale penalty', () {
      final at449 = _cand(
        'AGE_449',
        northMeters: 300.0,
        officialVacancies: 6,
        lastSnapshotSuccessAt: _baseNow.subtract(const Duration(seconds: 449)),
      );
      final at450 = _cand(
        'AGE_450',
        northMeters: 300.0,
        officialVacancies: 6,
        lastSnapshotSuccessAt: _baseNow.subtract(const Duration(seconds: 450)),
      );

      final result = engine.recommend([at449, at450], _req());
      expect(result.primaryPoolCount, 2);
      for (final card in result.allCards) {
        expect(card.vacancyUnknown, isFalse);
        expect(card.effectiveVacancies, 6);
        expect(card.tier, CandidateTier.primary);
        // 50*(1-300/1500) + 40*(6/15) = 40 + 16 = 56
        expect(card.totalScore, closeTo(56.0, 0.05));
      }
    });

    test('> 450s becomes unknown (not treated as 0) and enters backupUnknown', () {
      final expired451 = _cand(
        'EXP_451',
        officialVacancies: 25,
        lastSnapshotSuccessAt: _baseNow.subtract(const Duration(seconds: 451)),
      );
      final expiredRecord = _cand(
        'REC_451',
        officialVacancies: 25,
        lastSnapshotSuccessAt: _baseNow.subtract(const Duration(seconds: 60)),
        recordUpdatedAt: _baseNow.subtract(const Duration(seconds: 451)),
      );

      final result = engine.recommend([expired451, expiredRecord], _req());
      expect(result.primaryPoolCount, 0);
      expect(result.allTightBackupOnly, isTrue);
      expect(result.allCards.length, 2);
      for (final card in result.allCards) {
        expect(card.vacancyUnknown, isTrue);
        expect(card.effectiveVacancies, isNull);
        expect(card.tier, CandidateTier.backupUnknown);
        expect(card.breakdown.vacancyScore, 0.0);
      }
    });

    test('missing snapshot, degraded/failed/invalid source, or non-count becomes unknown', () {
      final items = [
        _cand('NO_TS', omitSnapshotTs: true, officialVacancies: 10),
        _cand('DEGRADED', sourceStatus: VacancySourceStatus.degraded),
        _cand('FAILED', sourceStatus: VacancySourceStatus.failed),
        _cand('INVALID', sourceStatus: VacancySourceStatus.invalid),
        _cand(
          'NO_COUNT',
          vacancyStatus: CandidateVacancyStatus.noCount,
          officialVacancies: -1,
        ),
        _cand(
          'NEG_RAW',
          vacancyStatus: CandidateVacancyStatus.count,
          officialVacancies: -1,
        ),
      ];

      final result = engine.recommend(items, _req());
      expect(result.primaryPoolCount, 0);
      expect(result.allTightBackupOnly, isTrue);
      expect(result.allCards.length, 5);
      expect(result.allCards.every((c) => c.vacancyUnknown), isTrue);
      expect(
        result.allCards.every((c) => c.tier == CandidateTier.backupUnknown),
        isTrue,
      );
    });

    test('fresh complete official 0 is completely excluded (not in primary or backup)', () {
      final fullOfficial = _cand('FULL_0', officialVacancies: 0);
      final closed = _cand(
        'CLOSED',
        officialVacancies: 10,
        vacancyStatus: CandidateVacancyStatus.closed,
      );
      final notForUse = _cand(
        'NU',
        facilityType: ParkingFacilityType.meter,
        officialVacancies: 10,
        vacancyStatus: CandidateVacancyStatus.notForUse,
      );
      final notOpen = _cand('SHUT', officialVacancies: 10, isOpen: false);

      final result = engine.recommend(
        [fullOfficial, closed, notForUse, notOpen],
        _req(),
      );
      expect(result.allCards, isEmpty);
      expect(result.allTightBackupOnly, isFalse);
      expect(result.needsExpansionPrompt, isTrue);
      expect(result.recommendedExpandedRadiusMeters, 3000.0);
    });

    test('expired or degraded official 0 degrades to unknown (participates in backup)', () {
      final expiredZero = _cand(
        'EXP_ZERO',
        officialVacancies: 0,
        lastSnapshotSuccessAt: _baseNow.subtract(const Duration(seconds: 500)),
      );
      final degradedZero = _cand(
        'DEG_ZERO',
        officialVacancies: 0,
        sourceStatus: VacancySourceStatus.degraded,
      );

      final result = engine.recommend([expiredZero, degradedZero], _req());
      expect(result.allCards.length, 2);
      expect(result.allCards.every((c) => c.vacancyUnknown), isTrue);
      expect(result.allTightBackupOnly, isTrue);
    });

    test('effectiveVacancies subtracts activeLocks', () {
      final result = engine.recommend(
        [_cand('CP', officialVacancies: 8, activeLocks: 3)],
        _req(),
      );

      expect(result.allCards.single.effectiveVacancies, 5);
      expect(result.allCards.single.tier, CandidateTier.primary);
    });
  });

  group('Backup ordering, 3+2 caps, tight backup & expansion prompt', () {
    test('strict tier order: >0 -> ==0 -> -1 -> -3 -> unknown', () {
      // Deliberately give worse distances to -1 than -3, and best distance to unknown,
      // to verify strict tier order overrides score.
      final candidates = [
        _cand(
          'UNK',
          northMeters: 10.0,
          omitSnapshotTs: true,
          officialVacancies: null,
        ),
        _cand('NEG3', northMeters: 20.0, officialVacancies: 1, activeLocks: 4),
        _cand('NEG1', northMeters: 1400.0, officialVacancies: 2, activeLocks: 3),
        _cand('ZERO', northMeters: 1450.0, officialVacancies: 3, activeLocks: 3),
        _cand('POS1', northMeters: 1490.0, officialVacancies: 2, activeLocks: 1),
      ];

      final result = engine.recommend(candidates, _req());
      expect(
        result.allCards.map((c) => c.candidate.carparkId),
        ['POS1', 'ZERO', 'NEG1', 'NEG3', 'UNK'],
      );
      expect(result.primaryPoolCount, 1);
      expect(result.backupTriggered, isTrue);
      expect(result.allTightBackupOnly, isFalse);
      expect(result.needsExpansionPrompt, isFalse);
      expect(result.primaryCards.length, 3);
      expect(result.backupCards.length, 2);
      expect(result.allCards.last.vacancyUnknown, isTrue);
      expect(result.allCards.first.isBackupFill, isFalse);
      expect(result.allCards[1].isBackupFill, isTrue);
    });

    test('caps at 3 primary + 2 backup and does not trigger backup when >= 5 primaries', () {
      final eightPrimaries = [
        for (var i = 0; i < 8; i++)
          _cand('P$i', northMeters: 100.0 + i * 50.0, officialVacancies: 10),
        _cand('B0', northMeters: 10.0, officialVacancies: 2, activeLocks: 2),
      ];

      final result = engine.recommend(eightPrimaries, _req());
      expect(result.primaryPoolCount, 8);
      expect(result.backupTriggered, isFalse);
      expect(result.primaryCards.length, 3);
      expect(result.backupCards.length, 2);
      expect(result.allCards.length, 5);
      expect(
        result.allCards.map((c) => c.candidate.carparkId),
        ['P0', 'P1', 'P2', 'P3', 'P4'],
      );
    });

    test('2 primaries + 4 backups fills 3 primaryCards + 2 backupCards', () {
      final candidates = [
        _cand('P1', northMeters: 200.0, officialVacancies: 5),
        _cand('P2', northMeters: 300.0, officialVacancies: 4),
        _cand('Z1', northMeters: 100.0, officialVacancies: 2, activeLocks: 2),
        _cand('N1', northMeters: 100.0, officialVacancies: 1, activeLocks: 2),
        _cand('N2', northMeters: 100.0, officialVacancies: 1, activeLocks: 3),
        _cand('U1', northMeters: 100.0, omitSnapshotTs: true),
      ];

      final result = engine.recommend(candidates, _req());
      expect(result.primaryPoolCount, 2);
      expect(result.backupTriggered, isTrue);
      expect(result.allTightBackupOnly, isFalse);
      expect(result.primaryCards.length, 3);
      expect(result.backupCards.length, 2);
      expect(
        result.allCards.map((c) => c.candidate.carparkId),
        ['P1', 'P2', 'Z1', 'N1', 'N2'],
      );
    });

    test('all <= 0 candidates directly output backup cards with allTightBackupOnly = true', () {
      final candidates = [
        _cand('Z', northMeters: 500.0, officialVacancies: 2, activeLocks: 2),
        _cand('N', northMeters: 200.0, officialVacancies: 1, activeLocks: 2),
        _cand('U', northMeters: 100.0, omitSnapshotTs: true),
      ];

      final result = engine.recommend(candidates, _req());
      expect(result.primaryPoolCount, 0);
      expect(result.backupTriggered, isTrue);
      expect(result.allTightBackupOnly, isTrue);
      expect(result.needsExpansionPrompt, isFalse);
      expect(
        result.allCards.map((c) => c.candidate.carparkId),
        ['Z', 'N', 'U'],
      );
    });

    test('0 selectable cards triggers needsExpansionPrompt once before expansion', () {
      final first = engine.recommend(
        [_cand('OUTSIDE', northMeters: 2000.0, officialVacancies: 10)],
        _req(),
      );
      expect(first.allCards, isEmpty);
      expect(first.allTightBackupOnly, isFalse);
      expect(first.needsExpansionPrompt, isTrue);
      expect(first.recommendedExpandedRadiusMeters, 3000.0);

      final second = engine.recommend(
        [_cand('FAR_OUTSIDE', northMeters: 4000.0, officialVacancies: 10)],
        _req(searchRadiusMeters: 3000.0, alreadyExpanded: true),
      );
      expect(second.allCards, isEmpty);
      expect(second.needsExpansionPrompt, isFalse);
      expect(second.recommendedExpandedRadiusMeters, isNull);
    });
  });

  group('Detour penalty & baseline', () {
    test('<= 180s delta incurs 0 penalty; > 180s incurs 5 pts per minute for both indoor & meter', () {
      final candidates = [
        _cand('FAST', northMeters: 300.0, officialVacancies: 15, etaSeconds: 120.0),
        _cand(
          'AT_180',
          northMeters: 300.0,
          officialVacancies: 15,
          etaSeconds: 300.0, // delta = 180s -> 0
        ),
        _cand(
          'INDOOR_4M',
          northMeters: 300.0,
          officialVacancies: 15,
          etaSeconds: 360.0, // delta = 240s -> (4-3)*5 = 5
        ),
        _cand(
          'METER_5M',
          facilityType: ParkingFacilityType.meter,
          northMeters: 300.0,
          officialVacancies: 15,
          etaSeconds: 420.0, // delta = 300s -> (5-3)*5 = 10
        ),
      ];

      final result = engine.recommend(candidates, _req());
      final byId = {for (final c in result.allCards) c.candidate.carparkId: c};

      expect(result.fastestEtaSeconds, 120.0);
      expect(byId['FAST']!.breakdown.detourPenalty, 0.0);
      expect(byId['AT_180']!.breakdown.detourPenalty, 0.0);
      expect(byId['INDOOR_4M']!.breakdown.detourPenalty, closeTo(5.0, 1e-6));
      expect(byId['METER_5M']!.breakdown.detourPenalty, closeTo(10.0, 1e-6));
      expect(
        result.allCards.map((c) => c.candidate.carparkId),
        ['AT_180', 'FAST', 'INDOOR_4M', 'METER_5M'],
      );
    });

    test('backup faster ETA never penalizes primary cards; backup-only uses backup min ETA', () {
      final withPrimary = engine.recommend(
        [
          _cand('BACKUP_FAST', officialVacancies: 1, activeLocks: 1, etaSeconds: 30.0),
          _cand('PRIM_A', officialVacancies: 10, etaSeconds: 300.0),
          _cand('PRIM_B', officialVacancies: 10, etaSeconds: 420.0),
        ],
        _req(),
      );
      expect(withPrimary.fastestEtaSeconds, 300.0);
      final byId = {for (final c in withPrimary.allCards) c.candidate.carparkId: c};
      expect(byId['PRIM_A']!.breakdown.detourPenalty, 0.0);
      expect(byId['PRIM_B']!.breakdown.detourPenalty, 0.0);

      final backupOnly = engine.recommend(
        [
          _cand('B1', officialVacancies: 1, activeLocks: 1, etaSeconds: 60.0),
          _cand('B2', officialVacancies: 1, activeLocks: 1, etaSeconds: 300.0), // delta 240s -> 5
        ],
        _req(),
      );
      expect(backupOnly.fastestEtaSeconds, 60.0);
      expect(backupOnly.allCards[0].candidate.carparkId, 'B1');
      expect(backupOnly.allCards[1].breakdown.detourPenalty, closeTo(5.0, 1e-6));
    });
  });

  group('Preferences, perk/pain/crowd signals & rank_cap', () {
    test('DriverPreference indoorOnly / smartHybrid / metersFocus', () {
      final candidates = [
        _cand('I1', northMeters: 100.0, officialVacancies: 10),
        _cand('I2', northMeters: 200.0, officialVacancies: 10),
        _cand(
          'M1',
          facilityType: ParkingFacilityType.meter,
          northMeters: 500.0,
          officialVacancies: 10,
        ),
      ];

      final indoorOnly = engine.recommend(
        candidates,
        _req(preference: DriverPreference.indoorOnly),
      );
      expect(
        indoorOnly.allCards.map((c) => c.candidate.carparkId),
        ['I1', 'I2'],
      );

      final hybrid = engine.recommend(
        candidates,
        _req(preference: DriverPreference.smartHybrid),
      );
      expect(
        hybrid.allCards.map((c) => c.candidate.carparkId),
        ['I1', 'I2', 'M1'],
      );

      final metersFocus = engine.recommend(
        candidates,
        _req(preference: DriverPreference.metersFocus),
      );
      expect(
        metersFocus.allCards.map((c) => c.candidate.carparkId),
        ['M1', 'I1', 'I2'],
      );
    });

    test('applies verified perk bonus, pain penalty, and crowd penalty', () {
      final activeObs = _baseNow.subtract(const Duration(hours: 1));
      final activeExp = _baseNow.add(const Duration(hours: 1));
      final expiredExp = _baseNow.subtract(const Duration(seconds: 1));

      final base = _cand('BASE', northMeters: 300.0, officialVacancies: 6); // 56
      final perkOk = _cand(
        'PERK_OK',
        northMeters: 300.0,
        officialVacancies: 6,
        perk: PerkSignal(
          confidence: 0.8,
          observedAt: activeObs,
          expiresAt: activeExp,
        ),
      );
      final perkLow = _cand(
        'PERK_LOW',
        northMeters: 300.0,
        officialVacancies: 6,
        perk: PerkSignal(
          confidence: 0.79,
          observedAt: activeObs,
          expiresAt: activeExp,
        ),
      );
      final painGeneral = _cand(
        'PAIN_GEN',
        northMeters: 300.0,
        officialVacancies: 6,
        pain: PainSignal(
          severity: PainSeverity.general,
          observedAt: activeObs,
          expiresAt: activeExp,
        ),
      );
      final painChronic = _cand(
        'PAIN_CHR',
        northMeters: 300.0,
        officialVacancies: 6,
        pain: PainSignal(
          severity: PainSeverity.chronic,
          observedAt: activeObs,
          expiresAt: activeExp,
        ),
      );
      final crowdExpired = _cand(
        'CROWD_EXP',
        northMeters: 300.0,
        officialVacancies: 6,
        crowdReport: CrowdReportSignal(
          independentReportSources: 2,
          windowExpiresAt: expiredExp,
        ),
      );

      final res = engine.recommend(
        [base, perkOk, perkLow, painGeneral, painChronic],
        _req(),
      );
      final byId = {for (final c in res.allCards) c.candidate.carparkId: c};

      expect(byId['PERK_OK']!.totalScore, closeTo(71.0, 0.05));
      expect(byId['PERK_LOW']!.totalScore, closeTo(56.0, 0.05));
      expect(byId['PAIN_GEN']!.totalScore, closeTo(36.0, 0.05));
      expect(byId['PAIN_CHR']!.totalScore, closeTo(16.0, 0.05));

      final crowdRes = engine.recommend([crowdExpired], _req());
      expect(crowdRes.allCards.single.crowdWarning, isFalse);
      expect(crowdRes.allCards.single.crowdRankCapped, isFalse);
      expect(crowdRes.allCards.single.breakdown.crowdPenalty, 0.0);
    });

    test('crowdRankCapped prevents capped card from beating first unreported card', () {
      // CAPPED has huge distance+vacancy+perk score (50+40+15-45 = 60),
      // while CLEAN has lower score (~2.67), yet CLEAN must lead.
      final capped = _cand(
        'CAPPED',
        northMeters: 10.0,
        officialVacancies: 15,
        perk: PerkSignal(
          confidence: 0.95,
          observedAt: _baseNow.subtract(const Duration(hours: 1)),
          expiresAt: _baseNow.add(const Duration(hours: 1)),
        ),
        crowdReport: CrowdReportSignal(
          independentReportSources: 2,
          windowExpiresAt: _baseNow.add(const Duration(minutes: 20)),
        ),
      );
      final clean = _cand('CLEAN', northMeters: 1450.0, officialVacancies: 1);
      final cleanBackup = _cand(
        'CLEAN_BACKUP',
        northMeters: 5.0,
        officialVacancies: 1,
        activeLocks: 1, // backupZero
      );

      final res = engine.recommend([capped, clean, cleanBackup], _req());
      expect(
        res.allCards.map((c) => c.candidate.carparkId),
        ['CLEAN', 'CAPPED', 'CLEAN_BACKUP'],
      );
      expect(res.allCards[1].crowdRankCapped, isTrue);
      expect(res.allCards[1].crowdWarning, isTrue);
    });
  });

  group('Stage-2 selectEtaTargets', () {
    test('returns all primary candidates with no 3/5/7 cap, or primaries + needed backups', () {
      final sevenPrimaries = [
        for (var i = 0; i < 7; i++)
          _cand('P$i', northMeters: 100.0 + i * 50.0, officialVacancies: 10),
        _cand('B0', northMeters: 50.0, officialVacancies: 1, activeLocks: 1),
      ];
      final targets7 = engine.selectEtaTargets(sevenPrimaries, _req());
      expect(targets7.length, 7);
      expect(targets7.map((c) => c.carparkId), ['P0', 'P1', 'P2', 'P3', 'P4', 'P5', 'P6']);

      final twoPrimaries = [
        _cand('P0', northMeters: 100.0, officialVacancies: 5),
        _cand('P1', northMeters: 200.0, officialVacancies: 5),
        _cand('Z0', northMeters: 300.0, officialVacancies: 1, activeLocks: 1),
        _cand('N1', northMeters: 100.0, officialVacancies: 1, activeLocks: 2),
        _cand('N3', northMeters: 50.0, officialVacancies: 1, activeLocks: 4),
        _cand('U0', northMeters: 10.0, omitSnapshotTs: true),
      ];
      final targets5 = engine.selectEtaTargets(twoPrimaries, _req());
      expect(
        targets5.map((c) => c.carparkId),
        ['P0', 'P1', 'Z0', 'N1', 'N3'],
      );
    });
  });
}
