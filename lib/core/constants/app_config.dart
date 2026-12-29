// lib/core/constants/app_config.dart（Flutter App 內畫面：設定、新手教學、今日行程；只讀原生狀態）
class AppConfig {
  static const int permissionTutorialPages = 6; // onboarding page count
  static const String todayTripsResetTimeHkt = "00:00"; // HKT；同 TodayTripStore
  static const List<String> tripRatingTags = ['GOOD', 'OK', 'BAD'];
  static const List<String> tripPerkStatusTags = ['VALID', 'INVALID', 'NONE'];
  static const int tripPerkNotesMaxChars = 140;
  static const int tripIssueTagsMaxCount = 3;
  static const String defaultDemoScenarioId = 'default';

  static const List<String> tripIssueTagCodes = [
    'NARROW_ENTRANCE',
    'STEEP_OR_NARROW_RAMP',
    'LOW_HEIGHT_LIMIT',
    'HARD_TO_FIND_ENTRANCE',
    'TIGHT_BAYS',
    'EXIT_QUEUE_SLOW',
    'PAYMENT_FRICTION',
    'SUSPECTED_OCCUPIED',
    'POOR_SIGNAL_INDOOR',
  ];

  static const Map<String, String> tripIssueTagLabels = {
    'NARROW_ENTRANCE': '入口偏窄',
    'STEEP_OR_NARROW_RAMP': '斜路窄彎',
    'LOW_HEIGHT_LIMIT': '限高較低',
    'HARD_TO_FIND_ENTRANCE': '入口難搵',
    'TIGHT_BAYS': '車位偏窄',
    'EXIT_QUEUE_SLOW': '出閘易塞',
    'PAYMENT_FRICTION': '繳費不便',
    'SUSPECTED_OCCUPIED': '疑似霸位',
    'POOR_SIGNAL_INDOOR': '場內無訊號',
  };

  /// 行程中圓形掣下面留白（邏輯像素），避開原生 Navigation SDK 底部 ETA footer。
  /// GoogleMap.setPadding 只移 logo／重新置中，唔會移動 ETA 卡。
  static const double inTripNavFooterClearance = 48;

  /// 「現場即泊」等待精確定位超過呢段時間後顯示非阻斷提示。
  static const Duration onSitePendingFixHintDelay = Duration(seconds: 15);

  /// 兩步輕量繞路確認卡（公廁、油站、充電站、AED、急症室等）自動逾時秒數範圍。
  static const int diversionConfirmMinTtlSeconds = 10;
  static const int diversionConfirmMaxTtlSeconds = 15;
  static const int diversionConfirmDefaultTtlSeconds = 15;
}
