import 'dart:convert';
import 'dart:io';

import 'package:copilot/core/trip/prefs_port.dart';
import 'package:copilot/core/utility/utility_dataset_store.dart';
import 'package:copilot/core/utility/utility_models.dart';
import 'package:flutter_test/flutter_test.dart';

Future<String> _readAssetFile(String path) => File(path).readAsString();

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('UtilityDatasetStore (real bundled assets/utility/)', () {
    test('loads manifest.json and all 7 JSON datasets via rootBundle with matching counts', () async {
      final store = UtilityDatasetStore();
      final manifest = await store.loadManifest();
      expect(manifest, isNotNull);
      expect(manifest!.schemaVersion, 1);
      expect(manifest.datasetCount, 7);
      expect(manifest.totalRecordCount, greaterThan(6000));

      for (final category in UtilityCategory.values) {
        final records = await store.loadCategory(category);
        final expectedCount = manifest.datasets[category.fileName]!.count;
        expect(records.length, expectedCount, reason: 'Count mismatch for ${category.fileName}');
      }
    });

    test('Haversine nearest lookup works across all 7 categories', () async {
      final store = UtilityDatasetStore(loadAsset: _readAssetFile);
      const lat = 22.3180;
      const lng = 114.1686;

      for (final category in UtilityCategory.values) {
        final nearest = await store.findNearest(category, lat: lat, lng: lng);
        expect(nearest, isNotNull, reason: 'Expected nearest for ${category.key}');
        expect(nearest!.kind, category.wireKind);
        expect(nearest.name.trim(), isNotEmpty);
        expect(nearest.distanceM, greaterThanOrEqualTo(0));
        expect(nearest.distanceM, lessThan(10000));
      }

      final ae = await store.findNearest(UtilityCategory.haAeHospitals, lat: 22.3143, lng: 114.1721);
      expect(ae!.name, contains('廣華'));
      expect(ae.waitTimeStatus, 'unavailable');
      expect(ae.waitTimeSummary, isNull);
      expect(ae.buildSpokenCue(), contains('急症室輪候時間暫時未更新'));

      final toilet = await store.findNearest(UtilityCategory.publicToilets, lat: 22.32343, lng: 114.16218);
      expect(toilet!.hasPairedPetrol, isTrue);
      expect(toilet.nearestPetrolM, lessThanOrEqualTo(500));
      expect(toilet.buildSpokenCue(), contains('油站連廁所'));
    });

    test('AED prefers street_level == true within 150m band and falls back when none in band', () async {
      final fakeAssets = <String, String>{
        UtilityCategory.aedLocations.assetPath: jsonEncode([
          {
            'id': 'aed:indoor',
            'name_tc': '室內 AED',
            'address_tc': '地址 A',
            'detail_location': '10樓辦公室',
            'lat': 22.3000,
            'lng': 114.1700,
            'street_level': false,
          },
          {
            'id': 'aed:street_near',
            'name_tc': '地面 AED',
            'address_tc': '地址 B',
            'detail_location': '地下大堂',
            'lat': 22.3008, // ~89m north (inside 150m band)
            'lng': 114.1700,
            'street_level': true,
          },
        ]),
      };
      final store = UtilityDatasetStore(
        loadAsset: (path) async => fakeAssets[path]!,
      );
      final hit = await store.findNearest(UtilityCategory.aedLocations, lat: 22.3000, lng: 114.1700);
      expect(hit!.id, 'aed:street_near');
      expect(hit.streetLevel, isTrue);
      expect(hit.buildSpokenCue(), contains('地面層'));

      // Outside 150m band -> pick closer indoor AED.
      final farAssets = <String, String>{
        UtilityCategory.aedLocations.assetPath: jsonEncode([
          {
            'id': 'aed:indoor_close',
            'name_tc': '近室內 AED',
            'address_tc': '地址 A',
            'lat': 22.3000,
            'lng': 114.1700,
            'street_level': false,
          },
          {
            'id': 'aed:street_far',
            'name_tc': '遠地面 AED',
            'address_tc': '地址 B',
            'lat': 22.3030, // ~334m north (outside 150m band)
            'lng': 114.1700,
            'street_level': true,
          },
        ]),
      };
      final farStore = UtilityDatasetStore(
        loadAsset: (path) async => farAssets[path]!,
      );
      final farHit = await farStore.findNearest(UtilityCategory.aedLocations, lat: 22.3000, lng: 114.1700);
      expect(farHit!.id, 'aed:indoor_close');
      expect(farHit.streetLevel, isFalse);
    });

    test('public toilet omits paired petrol info when distance > 500m', () async {
      final fakeAssets = <String, String>{
        UtilityCategory.publicToilets.assetPath: jsonEncode([
          {
            'id': 't1',
            'name_tc': '甲公廁',
            'address_tc': '某街',
            'lat': 22.30,
            'lng': 114.17,
            'nearest_petrol_id': 'petrol:9',
            'nearest_petrol_name': 'Too Far Shell',
            'nearest_petrol_m': 501,
          },
        ]),
      };
      final store = UtilityDatasetStore(loadAsset: (path) async => fakeAssets[path]!);
      final hit = await store.findNearest(UtilityCategory.publicToilets, lat: 22.30, lng: 114.17);
      expect(hit!.hasPairedPetrol, isFalse);
      expect(hit.nearestPetrolName, isNull);
      expect(hit.buildSpokenCue(), isNot(contains('油站連廁所')));
    });

    test('background manifest SHA-256 check skips offline, detects updates online, and survives errors', () async {
      final prefs = MemoryPrefsPort();
      final bundledManifest = jsonEncode({
        'schema_version': 1,
        'updated_at_utc': '2026-12-28T16:26:08Z',
        'datasets': {
          'public_toilets.json': {'count': 10, 'sha256': 'aaa', 'bytes': 100},
        },
      });
      final updatedManifest = jsonEncode({
        'schema_version': 1,
        'updated_at_utc': '2026-12-29T00:00:00Z',
        'datasets': {
          'public_toilets.json': {'count': 12, 'sha256': 'bbb', 'bytes': 120},
        },
      });

      var fetchCalls = 0;
      final store = UtilityDatasetStore(
        loadAsset: (_) async => bundledManifest,
        remoteManifestUri: Uri.parse('https://example.hk/manifest.json'),
        fetchRemoteManifest: (_) async {
          fetchCalls += 1;
          return updatedManifest;
        },
        prefs: prefs,
        nowUtc: () => DateTime.utc(2026, 12, 29, 4, 0, 0),
      );

      final offlineRes = await store.checkManifestUpdateInBackground(isOnline: false);
      expect(offlineRes.checked, isFalse);
      expect(offlineRes.skippedReason, 'offline');
      expect(fetchCalls, 0);

      final onlineRes = await store.checkManifestUpdateInBackground(isOnline: true);
      expect(onlineRes.checked, isTrue);
      expect(onlineRes.updateAvailable, isTrue);
      expect(onlineRes.changedFiles, ['public_toilets.json']);
      expect(store.cachedManifest!.remoteUpdateAvailable, isTrue);
      expect(prefs.getString(UtilityDatasetStore.manifestCheckPrefKey), isNotNull);

      final errStore = UtilityDatasetStore(
        loadAsset: (_) async => bundledManifest,
        remoteManifestUri: Uri.parse('https://example.hk/manifest.json'),
        fetchRemoteManifest: (_) async => throw Exception('boom'),
      );
      final errRes = await errStore.checkManifestUpdateInBackground(isOnline: true);
      expect(errRes.checked, isFalse);
      expect(errRes.skippedReason, 'fetch_error');
    });
  });
}
