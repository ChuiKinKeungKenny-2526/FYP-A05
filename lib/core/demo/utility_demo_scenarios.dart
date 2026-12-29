import '../constants/app_config.dart';
import '../trip/diversion_models.dart';
import '../utility/utility_dataset_store.dart';
import '../utility/utility_models.dart';

enum UtilityDemoScenarioId {
  toiletDiversionRestore(
    key: 'toilet',
    title: '1. 急搵公廁（油站連廁所 + 繞路確認 + 返去原目的地）',
    subtitle: '洋松街公廁附近（附 308m 油站提示），先問再轉，一鍵還原朗豪坊',
  ),
  petrolAndEv(
    key: 'petrol_ev',
    title: '2. 搵油站／EV 充電站',
    subtitle: '旺角一帶同步搵最近油站同電動車充電站',
  ),
  emergencyAed(
    key: 'aed',
    title: '3. 緊急搵 AED（優先地面層）',
    subtitle: '灣仔莊士敦道附近，驗證 street_level 地面層優先排序',
  ),
  nearestAeHospital(
    key: 'ae_hospital',
    title: '4. 搵最近急症室（正常輪候 + 降級提示）',
    subtitle: '廣華醫院附近，同時示範正常輪候同「暫時未更新」降級句式',
  ),
  offlineBoundaryA(
    key: 'offline',
    title: '5. 完全離線模式（Boundary A）',
    subtitle: '模擬斷網（online=false），直接由本地 assets/utility/ 覆到最近設施',
  );

  const UtilityDemoScenarioId({
    required this.key,
    required this.title,
    required this.subtitle,
  });

  final String key;
  final String title;
  final String subtitle;
}

class UtilityDemoRunResult {
  const UtilityDemoRunResult({
    required this.scenarioId,
    required this.title,
    required this.spokenCue,
    required this.summaryLines,
    required this.offlineMode,
    this.primaryDiversion,
    this.secondaryCandidate,
    this.degradedSpokenCue,
    this.priorDestinationName,
  });

  final UtilityDemoScenarioId scenarioId;
  final String title;
  final String spokenCue;
  final List<String> summaryLines;
  final bool offlineMode;
  final PendingDiversion? primaryDiversion;
  final UtilityCandidate? secondaryCandidate;
  final String? degradedSpokenCue;
  final String? priorDestinationName;
}

/// 可重現公共設施／語音繞路示範情境執行器（只用本地 assets/utility/，唔觸碰雲端正式資料）。
class UtilityDemoRunner {
  UtilityDemoRunner(this.utilityStore, {int Function()? nowMs})
      : _nowMs = nowMs ?? (() => DateTime.now().millisecondsSinceEpoch);

  final UtilityDatasetStore utilityStore;
  final int Function() _nowMs;

  static const String sampleOriginDestination = '朗豪坊';
  static const double sampleOriginDestLat = 22.3180;
  static const double sampleOriginDestLng = 114.1686;

  Future<UtilityDemoRunResult> run(UtilityDemoScenarioId id) async {
    final now = _nowMs();
    switch (id) {
      case UtilityDemoScenarioId.toiletDiversionRestore:
        const lat = 22.32343;
        const lng = 114.16218;
        final toilet = await utilityStore.findNearest(
          UtilityCategory.publicToilets,
          lat: lat,
          lng: lng,
        );
        if (toilet == null) return _empty(id, '本地公廁資料集暫無紀錄');
        final cue = toilet.buildSpokenCue();
        return UtilityDemoRunResult(
          scenarioId: id,
          title: id.title,
          spokenCue: cue,
          offlineMode: false,
          priorDestinationName: sampleOriginDestination,
          primaryDiversion: PendingDiversion(
            intent: 'FIND_TOILET',
            category: UtilityCategory.publicToilets,
            targetId: toilet.id,
            targetName: toilet.name,
            targetAddress: toilet.address,
            targetLat: toilet.lat,
            targetLng: toilet.lng,
            distanceM: toilet.distanceM,
            spokenCue: cue,
            createdAtMs: now,
            ttlSeconds: AppConfig.diversionConfirmDefaultTtlSeconds,
            candidate: toilet,
            sourceLayer: 'demo_scenario',
          ),
          summaryLines: [
            '原目的地：$sampleOriginDestination',
            '最近公廁：${toilet.name}（${toilet.formattedDistance}）',
            if (toilet.hasPairedPetrol)
              '油站連廁所提示：隔離 ${toilet.nearestPetrolM} 米有 ${toilet.nearestPetrolName}',
            '確認繞路後會將「$sampleOriginDestination」存落 1-slot 記憶，可一鍵返去',
          ],
        );

      case UtilityDemoScenarioId.petrolAndEv:
        const lat = 22.3205;
        const lng = 114.1660;
        final petrol = await utilityStore.findNearest(
          UtilityCategory.petrolStations,
          lat: lat,
          lng: lng,
        );
        final ev = await utilityStore.findNearest(
          UtilityCategory.evChargers,
          lat: lat,
          lng: lng,
        );
        if (petrol == null && ev == null) return _empty(id, '本地油站／充電站資料集暫無紀錄');
        final primary = petrol ?? ev!;
        final cue = primary.buildSpokenCue();
        return UtilityDemoRunResult(
          scenarioId: id,
          title: id.title,
          spokenCue: cue,
          offlineMode: false,
          secondaryCandidate: petrol != null ? ev : null,
          primaryDiversion: PendingDiversion(
            intent: primary.category?.voiceIntent ?? 'FIND_PETROL',
            category: primary.category,
            targetId: primary.id,
            targetName: primary.name,
            targetAddress: primary.address,
            targetLat: primary.lat,
            targetLng: primary.lng,
            distanceM: primary.distanceM,
            spokenCue: cue,
            createdAtMs: now,
            ttlSeconds: AppConfig.diversionConfirmDefaultTtlSeconds,
            candidate: primary,
            sourceLayer: 'demo_scenario',
          ),
          summaryLines: [
            if (petrol != null) '最近油站：${petrol.name}（${petrol.formattedDistance}）',
            if (ev != null) '最近充電站：${ev.name}（${ev.formattedDistance}）',
            if (ev?.metadataHint != null) '充電詳情：${ev!.metadataHint}',
          ],
        );

      case UtilityDemoScenarioId.emergencyAed:
        const lat = 22.2774;
        const lng = 114.1762;
        final aed = await utilityStore.findNearest(
          UtilityCategory.aedLocations,
          lat: lat,
          lng: lng,
        );
        if (aed == null) return _empty(id, '本地 AED 資料集暫無紀錄');
        final cue = aed.buildSpokenCue();
        return UtilityDemoRunResult(
          scenarioId: id,
          title: id.title,
          spokenCue: cue,
          offlineMode: false,
          primaryDiversion: PendingDiversion(
            intent: 'FIND_AED',
            category: UtilityCategory.aedLocations,
            targetId: aed.id,
            targetName: aed.name,
            targetAddress: aed.address,
            targetLat: aed.lat,
            targetLng: aed.lng,
            distanceM: aed.distanceM,
            spokenCue: cue,
            createdAtMs: now,
            ttlSeconds: AppConfig.diversionConfirmDefaultTtlSeconds,
            candidate: aed,
            sourceLayer: 'demo_scenario',
          ),
          summaryLines: [
            '最近 AED：${aed.name}（${aed.formattedDistance}）',
            '地面層優先（street_level）：${aed.streetLevel == true ? '是（150m 帶內優先）' : '否（附近無地面層）'}',
            if ((aed.detailLocation ?? '').isNotEmpty) '詳細位置：${aed.detailLocation}',
          ],
        );

      case UtilityDemoScenarioId.nearestAeHospital:
        const lat = 22.3143;
        const lng = 114.1721;
        final baseHospital = await utilityStore.findNearest(
          UtilityCategory.haAeHospitals,
          lat: lat,
          lng: lng,
        );
        if (baseHospital == null) return _empty(id, '本地急症室醫院資料集暫無紀錄');
        final liveSample = UtilityCandidate(
          kind: baseHospital.kind,
          id: baseHospital.id,
          code: baseHospital.code,
          name: baseHospital.name,
          nameEn: baseHospital.nameEn,
          address: baseHospital.address,
          district: baseHospital.district,
          clusterTc: baseHospital.clusterTc,
          lat: baseHospital.lat,
          lng: baseHospital.lng,
          distanceM: baseHospital.distanceM,
          waitTimeStatus: 'ok',
          waitTimeSummary: '超過 2 小時（示範數值）',
        );
        final liveCue = liveSample.buildSpokenCue();
        final degradedCue = baseHospital.buildSpokenCue();
        return UtilityDemoRunResult(
          scenarioId: id,
          title: id.title,
          spokenCue: liveCue,
          degradedSpokenCue: degradedCue,
          offlineMode: false,
          secondaryCandidate: baseHospital,
          primaryDiversion: PendingDiversion(
            intent: 'FIND_AE_HOSPITAL',
            category: UtilityCategory.haAeHospitals,
            targetId: liveSample.id,
            targetName: liveSample.name,
            targetAddress: liveSample.address,
            targetLat: liveSample.lat,
            targetLng: liveSample.lng,
            distanceM: liveSample.distanceM,
            spokenCue: liveCue,
            createdAtMs: now,
            ttlSeconds: AppConfig.diversionConfirmDefaultTtlSeconds,
            candidate: liveSample,
            sourceLayer: 'demo_scenario',
          ),
          summaryLines: [
            '最近急症室：${baseHospital.name}（${baseHospital.formattedDistance}）',
            '正常口播（示範輪候）：$liveCue',
            '降級／離線口播：$degradedCue',
          ],
        );

      case UtilityDemoScenarioId.offlineBoundaryA:
        const lat = 22.3180;
        const lng = 114.1686;
        final offlineToilet = await utilityStore.findNearest(
          UtilityCategory.publicToilets,
          lat: lat,
          lng: lng,
        );
        final offlineAe = await utilityStore.findNearest(
          UtilityCategory.haAeHospitals,
          lat: lat,
          lng: lng,
        );
        if (offlineToilet == null) return _empty(id, '本地離線資料集暫無紀錄');
        final cue = offlineToilet.buildSpokenCue();
        return UtilityDemoRunResult(
          scenarioId: id,
          title: id.title,
          spokenCue: cue,
          offlineMode: true,
          secondaryCandidate: offlineAe,
          primaryDiversion: PendingDiversion(
            intent: 'FIND_TOILET',
            category: UtilityCategory.publicToilets,
            targetId: offlineToilet.id,
            targetName: offlineToilet.name,
            targetAddress: offlineToilet.address,
            targetLat: offlineToilet.lat,
            targetLng: offlineToilet.lng,
            distanceM: offlineToilet.distanceM,
            spokenCue: cue,
            createdAtMs: now,
            ttlSeconds: AppConfig.diversionConfirmDefaultTtlSeconds,
            candidate: offlineToilet,
            sourceLayer: 'offline_utility',
          ),
          summaryLines: [
            '狀態：完全離線（Boundary A，零雲端呼叫、唔變灰燈）',
            '本地公廁：${offlineToilet.name}（${offlineToilet.formattedDistance}）',
            if (offlineAe != null)
              '本地急症室：${offlineAe.name}（急症室輪候時間暫時未更新）',
          ],
        );
    }
  }

  UtilityDemoRunResult _empty(UtilityDemoScenarioId id, String message) =>
      UtilityDemoRunResult(
        scenarioId: id,
        title: id.title,
        spokenCue: message,
        summaryLines: [message],
        offlineMode: id == UtilityDemoScenarioId.offlineBoundaryA,
      );
}
