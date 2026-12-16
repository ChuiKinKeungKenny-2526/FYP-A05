import 'dart:io';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/poi/trie_result.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('TripRuntime.loadPoiResolver loads stt_typo_corpus.json alongside hk_poi_master.json', () async {
    final resolver = await TripRuntime.loadPoiResolver(
      loadAsset: (key) async => File(key).readAsStringSync(),
    );
    expect(resolver, isNotNull);
    expect(resolver!.typo.entries.length, greaterThanOrEqualTo(40));

    expect((resolver.resolve('狼毫坊') as Hit).poi.id, 'ig:560878');
    expect((resolver.resolve('尖沙嘴') as Hit).poi.id, 'pn:2423');
    expect((resolver.resolve('銅羅灣') as Hit).poi.id, 'pn:95');
    expect((resolver.resolve('MOKO') as Hit).poi.id, 'ig:541225');
  });

  test('TripRuntime.loadPoiResolver falls back to empty typo corpus on typo asset failure', () async {
    final resolver = await TripRuntime.loadPoiResolver(
      loadAsset: (key) async {
        if (key == 'assets/poi/hk_poi_master.json') {
          return File(key).readAsStringSync();
        }
        throw StateError('missing typo asset');
      },
    );
    expect(resolver, isNotNull);
    expect(resolver!.typo.entries, isEmpty);
    expect((resolver.resolve('朗豪坊') as Hit).poi.id, 'ig:560878');
    expect(resolver.resolve('時代講場'), isA<Miss>());
  });

  test('TripRuntime.loadPoiResolver returns null when hk_poi_master.json fails', () async {
    final resolver = await TripRuntime.loadPoiResolver(
      loadAsset: (_) async => throw StateError('missing poi asset'),
    );
    expect(resolver, isNull);
  });
}
