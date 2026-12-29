import '../poi/stt_typo.dart';

/// 本機廣東話語音前置分類（Layer 0 安全控制、還原原本目的地、公共設施查詢、確認回覆）。
/// 與 `server/app/voice_intent_service.py` 規則保持一致。
class LocalVoiceMatcher {
  LocalVoiceMatcher._();

  static final RegExp _trimPunct = RegExp(r'^[。！!？?，,、…；;.\s]+|[。！!？?，,、…；;.\s]+$');
  static final RegExp _wakePrefix = RegExp(r'^(?:泊車助手|泊得住)[，,、\s]*');
  static final RegExp _politePrefix = RegExp(r'^(?:唔好意思|唔該|麻煩你|麻煩|請問)[，,、\s]*');
  static final RegExp _aedEn = RegExp(r'(?<![a-z0-9])aed(?![a-z0-9])', caseSensitive: false);

  static const List<String> _unmuteNavTokens = ['開返導航聲', '恢復導航聲', '取消導航靜音', '開導航聲', '導航開聲'];
  static const List<String> _unmuteCopilotTokens = ['開返聲', '取消靜音', '恢復語音', '開返副駕聲', '副駕開聲', '開聲'];
  static const List<String> _muteNavTokens = ['導航靜音', '熄導航聲', '關導航聲', '熄咗導航聲', '靜音導航'];
  static const List<String> _muteCopilotTokens = ['副駕靜音', '靜音', '收聲', '熄副駕聲', '關閉副駕語音'];

  static const List<String> _cancelContainsTokens = [
    '唔使',
    '唔洗',
    '唔駛',
    '算啦',
    '取消',
    '收埋',
    '等等',
    '唔好再講',
    '唔好講',
    '唔好啦',
  ];

  static const List<String> _restoreTripTokens = [
    '返去原目的地',
    '返去原本目的地',
    '返回原本目的地',
    '繼續去原本嗰度',
    '返去原本嗰度',
    '繼續原本行程',
    '恢復上次行程',
    '恢復行程',
    '返去原本',
  ];

  static const List<String> _aeHospitalTokens = ['急症室', '睇急症', '入急症', '醫院急症', 'a&e'];
  static const List<String> _aedTextTokens = ['心臟起搏器', '心臟去顫器', '自動體外心臟去顫器', '除顫器', '電擊機'];
  static const List<String> _toiletTokens = ['公廁', '廁所', '洗手間', '屙尿', '人有三急', 'toilet', 'washroom', 'restroom'];
  static const List<String> _evTokens = ['充電站', '叉電站', '充電位', '叉電位', '充電', '叉電', '快充', '中充', 'ev charger'];
  static const List<String> _lpgTokens = ['石油氣站', '石油氣', '入氣站', '入氣', '加氣站', '加氣', 'lpg'];
  static const List<String> _petrolTokens = ['油站', '加油站', '入油', '加油', '入電油', '入柴油', 'petrol', 'gas station'];

  static const Set<String> _pendingYesExact = {
    '好',
    '好的',
    '好呀',
    '確認',
    '係',
    '去',
    '去啦',
    '去呢個',
    '就呢個',
    '轉過去',
    '轉啦',
    'yes',
    'ok',
  };

  static const Set<String> _pendingNoExact = {
    '唔要',
    '唔去',
    '唔係',
    '唔好',
    'no',
    'nope',
  };

  static String normalizeText(String raw, {SttTypoCorpus? typo}) {
    var current = stripPrefixes(raw);
    if (typo != null && current.isNotEmpty) {
      final compact = current.toLowerCase();
      current = typo.entries[compact] ?? current;
    }
    return current;
  }

  static String stripPrefixes(String raw) {
    var current = raw.trim().replaceAll(_trimPunct, '');
    var changed = true;
    while (changed && current.isNotEmpty) {
      changed = false;
      final afterWake = current.replaceFirst(_wakePrefix, '').trim().replaceAll(_trimPunct, '');
      if (afterWake != current) {
        current = afterWake;
        changed = true;
        continue;
      }
      final afterPolite = current.replaceFirst(_politePrefix, '').trim().replaceAll(_trimPunct, '');
      if (afterPolite != current) {
        current = afterPolite;
        changed = true;
      }
    }
    return current;
  }

  /// Layer 0 安全指令：無論係離線定係開啟「純雲端語音判斷（測試）」，永遠本機即時攔截。
  static String? matchLayer0(String raw) {
    final core = stripPrefixes(raw);
    if (core.isEmpty) return null;
    if (_unmuteNavTokens.any(core.contains)) return 'UNMUTE_NAV';
    if (_unmuteCopilotTokens.any(core.contains)) return 'UNMUTE_COPILOT';
    if (_muteNavTokens.any(core.contains)) return 'MUTE_NAV';
    if (_muteCopilotTokens.any(core.contains)) return 'MUTE_COPILOT';
    if (_isCancel(core)) return 'CANCEL';
    return null;
  }

  static bool _isCancel(String core) {
    if (_cancelContainsTokens.any(core.contains)) return true;
    if (core.startsWith('唔好')) return true;
    final strippedParking = core
        .replaceAll('停車場', '')
        .replaceAll('停車塲', '')
        .replaceAll('停車', '')
        .replaceAll('停泊', '');
    return strippedParking.contains('停');
  }

  static bool isRestorePreviousTrip(String raw, {SttTypoCorpus? typo}) {
    final core = normalizeText(raw, typo: typo);
    if (core.isEmpty) return false;
    return _restoreTripTokens.any(core.contains);
  }

  static String? matchPendingReply(String raw) {
    final core = stripPrefixes(raw).toLowerCase();
    if (core.isEmpty) return null;
    if (_pendingYesExact.contains(core)) return 'CONFIRM_YES';
    if (_pendingNoExact.contains(core)) return 'CONFIRM_NO';
    return null;
  }

  static String? matchUtilityIntent(String raw, {SttTypoCorpus? typo}) {
    final core = normalizeText(raw, typo: typo);
    if (core.isEmpty) return null;
    final lowered = core.toLowerCase();
    if (_aeHospitalTokens.any(lowered.contains)) return 'FIND_AE_HOSPITAL';
    if (_aedEn.hasMatch(core) || _aedTextTokens.any(core.contains)) return 'FIND_AED';
    if (_toiletTokens.any(lowered.contains)) return 'FIND_TOILET';
    if (_evTokens.any(lowered.contains)) return 'FIND_EV_CHARGER';
    if (_lpgTokens.any(lowered.contains)) return 'FIND_LPG';
    if (_petrolTokens.any(lowered.contains)) return 'FIND_PETROL';
    return null;
  }
}
