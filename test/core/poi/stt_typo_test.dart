import 'dart:convert';
import 'dart:io';

import 'package:copilot/core/poi/local_poi_trie.dart';
import 'package:copilot/core/poi/poi_name_resolver.dart';
import 'package:copilot/core/poi/stt_typo.dart';
import 'package:copilot/core/poi/trie_result.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final trie = LocalPoiTrie.fromJsonString(File('assets/poi/hk_poi_master.json').readAsStringSync());
  final corpusText = File('assets/poi/stt_typo_corpus.json').readAsStringSync();
  final typo = SttTypoCorpus.fromJsonString(corpusText);
  final resolver = PoiNameResolver(trie: trie, typo: typo);

  test('normalize already resolves spaced latin', () {
    expect((trie.lookup('A P M') as Hit).poi.id, 'ig:558653');
    expect((trie.lookup('I F C') as Hit).poi.id, 'ig:548350');
    expect((trie.lookup('ＡＰＭ') as Hit).poi.id, 'ig:558653');
  });

  test('required seeds hit expected ids', () {
    const expected = {
      '太古成': 'ig:533687',
      '朗豪方': 'ig:560878',
      '狼毫坊': 'ig:560878',
      '海港成': 'ig:530031',
      '時代廣塲': 'ig:529300',
      '時代講場': 'ig:529300',
      '又一成': 'ig:530276',
      '原方': 'ig:541705',
      '玄方': 'ig:541705',
      'k一一': 'ig:21137900',
      'k十一': 'ig:21137900',
    };
    for (final entry in expected.entries) {
      final result = resolver.resolve(entry.key);
      expect(result, isA<Hit>(), reason: entry.key);
      expect((result as Hit).poi.id, entry.value, reason: entry.key);
    }
    expect(typo.entries.length, greaterThanOrEqualTo(40));
  });

  test('all corpus entries are valid, unique, and resolve appropriately by category', () {
    final decoded = jsonDecode(corpusText);
    expect(decoded, isA<List>());
    final list = decoded as List;
    expect(list.length, inInclusiveRange(60, 120));

    final seenFrom = <String>{};
    for (final item in list) {
      final map = item as Map<String, Object?>;
      final from = map['from'] as String;
      final to = map['to'] as String;
      final category = map['category'] as String?;
      final normFrom = LocalPoiTrie.normalize(from);
      final normTo = LocalPoiTrie.normalize(to);
      expect(normFrom, isNotEmpty, reason: 'empty from');
      expect(normTo, isNotEmpty, reason: 'empty to');
      expect(seenFrom.add(normFrom), isTrue, reason: 'duplicate from: $from');

      if (category == null || category == 'poi') {
        final targetResult = resolver.resolve(to);
        expect(targetResult, isA<Hit>(), reason: 'to=$to');
        final fromResult = resolver.resolve(from);
        expect(fromResult, isA<Hit>(), reason: 'from=$from -> to=$to');
        expect((fromResult as Hit).poi.id, (targetResult as Hit).poi.id, reason: '$from vs $to');
      } else {
        expect(category, anyOf('utility', 'command'), reason: 'unexpected category: $category');
        expect(normFrom, isNot(equals(normTo)), reason: 'no-op mapping: $from -> $to');
        expect(typo.apply(normFrom), normTo, reason: '$from -> $to');
      }
    }
  });

  test('utility and command Cantonese STT homophones normalize cleanly', () {
    const expected = {
      '公次': '公廁',
      '工廁': '公廁',
      '郵站': '油站',
      '遊站': '油站',
      '加郵站': '加油站',
      '沖電': '充電',
      '沖電站': '充電站',
      '急証室': '急症室',
      '急政室': '急症室',
      '起博器': '起搏器',
      '起膊器': '起搏器',
      '表位': '錶位',
      '標位': '錶位',
      '街表': '街錶',
      '街標': '街錶',
      '詳細的': '詳細啲',
      '靜陰': '靜音',
      '搵味': '搵位',
      '搵為': '搵位',
      '博車': '泊車',
      '轉長': '轉場',
      '開翻聲': '開返聲',
      '開翻導航聲': '開返導航聲',
    };
    for (final entry in expected.entries) {
      expect(
        typo.apply(LocalPoiTrie.normalize(entry.key)),
        LocalPoiTrie.normalize(entry.value),
        reason: '${entry.key} -> ${entry.value}',
      );
    }
  });

  test('expanded homophones and major mall aliases hit exact POIs', () {
    const expected = {
      '狼毫坊': 'ig:560878',
      '原方': 'ig:541705',
      '尖沙嘴': 'pn:2423',
      '銅羅灣': 'pn:95',
      '網角': 'pn:1132',
      '官塘': 'pn:783',
      '全灣': 'pn:2474',
      '少田': 'pn:1717',
      '希順': 'ig:555531',
      '希慎': 'ig:555531',
      'Hysan': 'ig:555531',
      '新世紀': 'ig:541225',
      'MOKO': 'ig:541225',
      'Elements': 'ig:541705',
      'FW': 'ig:530276',
      'HC': 'ig:530031',
      'LP': 'ig:560878',
      'PP': 'ig:563812',
      '太古廣場': 'ig:563812',
      '太古廣塲': 'ig:563812',
      '太古城': 'ig:533687',
      'K11': 'ig:21137900',
      '新城市廣塲': 'ig:539328',
      'YOHO': 'ig:21138105',
      '形點': 'ig:21138105',
      '國金': 'ig:548350',
      'a p m': 'ig:558653',
      'i f c': 'ig:548350',
    };
    for (final entry in expected.entries) {
      final result = resolver.resolve(entry.key);
      expect(result, isA<Hit>(), reason: entry.key);
      expect((result as Hit).poi.id, entry.value, reason: entry.key);
    }

    final cityplaza = resolver.resolve('太古城') as Hit;
    final pacificPlace = resolver.resolve('太古廣場') as Hit;
    expect(cityplaza.poi.id, isNot(pacificPlace.poi.id));
  });
}
