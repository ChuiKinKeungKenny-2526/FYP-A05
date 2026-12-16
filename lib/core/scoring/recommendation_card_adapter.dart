import 'dart:math';

import '../net/recommend_response.dart';
import '../net/recommendation_card.dart';
import '../poi/local_poi_trie.dart';
import '../poi/trie_result.dart';
import '../preferences/preference_manager.dart';
import 'hk_geo.dart';
import 'parking_scoring_engine.dart';
import 'scoring_models.dart';

class AdaptedScoringResult {
  const AdaptedScoringResult({
    required this.cards,
    required this.result,
    required this.primaryCardCount,
  });

  final List<RecommendationCard> cards;
  final ScoringResult result;
  final int primaryCardCount;
}

/// Bridges cloud/fixture [RecommendationCard] + [RecommendResponse] metadata to
/// [ParkingScoringEngine] and maps [ScoringResult] back to UI cards (DEC-026).
class RecommendationCardAdapter {
  const RecommendationCardAdapter._();

  static AdaptedScoringResult score({
    required List<RecommendationCard> cards,
    RecommendResponse? response,
    double? destLat,
    double? destLng,
    String? destName,
    String? destPoiId,
    HkRegion destRegion = HkRegion.unknown,
    LocalPoiTrie? trie,
    DriverPreference preference = DriverPreference.smartHybrid,
    DateTime? now,
    double? searchRadiusMeters,
    bool alreadyExpanded = false,
    ParkingScoringEngine engine = const ParkingScoringEngine(),
  }) {
    final effectiveNow = _resolveEffectiveNow(response, fallbackNow: now);
    final snapshotTs = _resolveSnapshotTimestamp(response, effectiveNow);
    final sourceStatus = _mapSourceStatus(response?.sourceStatus);

    final hasValidDest = _hasValidCoord(destLat, destLng);
    final effDestLat = hasValidDest ? destLat! : 0.0;
    final effDestLng = hasValidDest ? destLng! : 0.0;

    final resolvedDestRegion = destRegion != HkRegion.unknown
        ? destRegion
        : resolveRegion(
            poiId: destPoiId,
            name: destName,
            trie: trie,
          );

    final byCandidate =
        Map<ScoringCandidate, ({RecommendationCard card, bool hasRealCoords})>.identity();
    final candidates = <ScoringCandidate>[];

    for (final card in cards) {
      final cardHasRealCoords =
          hasValidDest && _hasValidCoord(card.gateLat, card.gateLng);
      final double candLat;
      final double candLng;
      if (cardHasRealCoords) {
        candLat = card.gateLat!;
        candLng = card.gateLng!;
      } else {
        final distM = max(0, card.distanceMeters);
        candLat = effDestLat +
            (distM / GeoUtils.earthRadiusMeters) * (180.0 / pi);
        candLng = effDestLng;
      }

      final candRegion = resolveRegion(
        explicitRegion: card.region,
        explicitDistrict: card.district,
        name: card.name,
        trie: trie,
      );

      final crowdReport = (card.crowdWarning || card.rankCapped)
          ? CrowdReportSignal(
              independentReportSources: card.rankCapped ? 2 : 1,
              windowExpiresAt: effectiveNow.add(const Duration(minutes: 30)),
              explicitWarning: card.crowdWarning,
              explicitRankCapped: card.rankCapped,
            )
          : null;

      final candidate = ScoringCandidate(
        carparkId: card.carparkId,
        name: card.name,
        facilityType: ParkingFacilityType.fromWire(card.type),
        lat: candLat,
        lng: candLng,
        region: candRegion,
        isOpen: true,
        officialVacancies: card.vacancies < 0 ? null : card.vacancies,
        vacancyStatus: _mapVacancyStatus(card),
        sourceStatus: sourceStatus,
        lastSnapshotSuccessAt: snapshotTs,
        recordUpdatedAt: _parseUtc(card.sourceUpdatedAt),
        activeLocks: max(0, card.activeLocks),
        etaSeconds: card.etaSeconds,
        crowdReport: crowdReport,
      );

      byCandidate[candidate] = (card: card, hasRealCoords: cardHasRealCoords);
      candidates.add(candidate);
    }

    final result = engine.recommend(
      candidates,
      ScoringRequest(
        destLat: effDestLat,
        destLng: effDestLng,
        destRegion: resolvedDestRegion,
        now: effectiveNow,
        preference: preference,
        searchRadiusMeters: searchRadiusMeters,
        alreadyExpanded: alreadyExpanded,
      ),
    );

    final primaryCardCount =
        min(result.primaryPoolCount, result.primaryCards.length);
    final allScored = result.allCards;
    final adaptedCards = <RecommendationCard>[];
    for (var i = 0; i < allScored.length; i++) {
      final scored = allScored[i];
      final entry = byCandidate[scored.candidate]!;
      final isBackup = i >= primaryCardCount || scored.isBackupFill;
      adaptedCards.add(
        entry.card.copyWith(
          distanceMeters: entry.hasRealCoords
              ? scored.distanceToDestMeters.round()
              : entry.card.distanceMeters,
          isBackup: isBackup,
          vacancyUnknown: scored.vacancyUnknown,
        ),
      );
    }

    return AdaptedScoringResult(
      cards: adaptedCards,
      result: result,
      primaryCardCount: primaryCardCount,
    );
  }

  /// Resolves a Hong Kong macro-region from explicit fields or local POI index.
  /// Unknown places safely fall back to [HkRegion.unknown] (never excluded).
  static HkRegion resolveRegion({
    String? explicitRegion,
    String? explicitDistrict,
    String? poiId,
    String? name,
    LocalPoiTrie? trie,
  }) {
    final fromExplicitRegion = _regionFromText(explicitRegion, codeFirst: true);
    if (fromExplicitRegion != HkRegion.unknown) return fromExplicitRegion;

    final fromExplicitDistrict =
        _regionFromText(explicitDistrict, codeFirst: false);
    if (fromExplicitDistrict != HkRegion.unknown) return fromExplicitDistrict;

    if (trie != null) {
      final cleanId = poiId?.trim();
      if (cleanId != null && cleanId.isNotEmpty) {
        final poi = trie.findById(cleanId);
        if (poi != null) {
          final fromPoi = _regionFromText(poi.district, codeFirst: false);
          if (fromPoi != HkRegion.unknown) return fromPoi;
        }
      }

      final cleanName = name?.trim();
      if (cleanName != null && cleanName.isNotEmpty) {
        final lookup = trie.lookup(cleanName);
        if (lookup is Hit) {
          final fromHit =
              _regionFromText(lookup.poi.district, codeFirst: false);
          if (fromHit != HkRegion.unknown) return fromHit;
        }
      }
    }

    final fromName = _regionFromText(name, codeFirst: false);
    if (fromName != HkRegion.unknown) return fromName;

    return HkRegion.unknown;
  }

  static HkRegion _regionFromText(String? text, {required bool codeFirst}) {
    if (text == null || text.trim().isEmpty) return HkRegion.unknown;
    if (codeFirst) {
      final byCode = HkRegion.fromCode(text);
      if (byCode != HkRegion.unknown) return byCode;
      return HkRegion.fromDistrict(text);
    }
    final byDistrict = HkRegion.fromDistrict(text);
    if (byDistrict != HkRegion.unknown) return byDistrict;
    return HkRegion.fromCode(text);
  }

  static bool _hasValidCoord(double? lat, double? lng) {
    if (lat == null || lng == null) return false;
    if (!lat.isFinite || !lng.isFinite) return false;
    return !(lat == 0.0 && lng == 0.0);
  }

  static DateTime _resolveEffectiveNow(
    RecommendResponse? response, {
    DateTime? fallbackNow,
  }) {
    final serverNow = _parseUtc(response?.serverNow);
    if (serverNow != null) return serverNow;

    final processedAt = _parseUtc(response?.processedAt);
    if (processedAt != null) return processedAt;

    final snapshotTs = _parseUtc(response?.sourceSnapshotTs);
    if (snapshotTs != null) {
      final age = max(0, response?.dataAgeSeconds ?? 0);
      return snapshotTs.add(Duration(seconds: age));
    }

    return fallbackNow?.toUtc() ?? DateTime.now().toUtc();
  }

  static DateTime _resolveSnapshotTimestamp(
    RecommendResponse? response,
    DateTime effectiveNow,
  ) {
    final snapshotTs = _parseUtc(response?.sourceSnapshotTs);
    if (snapshotTs != null) return snapshotTs;

    final age = response?.dataAgeSeconds ?? 0;
    if (age > 0) {
      return effectiveNow.subtract(Duration(seconds: age));
    }
    return effectiveNow;
  }

  static DateTime? _parseUtc(String? raw) {
    if (raw == null) return null;
    final trimmed = raw.trim();
    if (trimmed.isEmpty) return null;
    return DateTime.tryParse(trimmed)?.toUtc();
  }

  static VacancySourceStatus _mapSourceStatus(String? raw) {
    final normalized = raw?.trim().toLowerCase() ?? '';
    return switch (normalized) {
      '' || 'ok' => VacancySourceStatus.ok,
      'degraded' => VacancySourceStatus.degraded,
      'failed' => VacancySourceStatus.failed,
      'invalid' => VacancySourceStatus.invalid,
      _ => VacancySourceStatus.degraded,
    };
  }

  static CandidateVacancyStatus _mapVacancyStatus(RecommendationCard card) {
    if (card.isStale) return CandidateVacancyStatus.sourceStale;

    final raw = card.vacancyStatus?.trim().toUpperCase();
    if (raw != null && raw.isNotEmpty) {
      return switch (raw) {
        'COUNT' => CandidateVacancyStatus.count,
        'NO_COUNT' => CandidateVacancyStatus.noCount,
        'SOURCE_STALE' => CandidateVacancyStatus.sourceStale,
        'CLOSED' => CandidateVacancyStatus.closed,
        'NOT_FOR_USE' => CandidateVacancyStatus.notForUse,
        'UNKNOWN' => CandidateVacancyStatus.unknown,
        _ => CandidateVacancyStatus.unknown,
      };
    }

    if (card.availability == CardAvailability.unconfirmed) {
      return CandidateVacancyStatus.noCount;
    }
    if (card.availability == CardAvailability.lastKnownZero ||
        card.availability == CardAvailability.staleEstimate) {
      return CandidateVacancyStatus.sourceStale;
    }
    if (card.vacancies < 0) {
      return CandidateVacancyStatus.noCount;
    }
    return CandidateVacancyStatus.count;
  }
}
