import 'package:flutter/material.dart';

/// 一套顏色（深色＝「夜航儀表」；淺色＝日間白／淺灰面板）。
class V2Palette {
  const V2Palette({
    required this.isDark,
    required this.canvas,
    required this.panel,
    required this.panelRaised,
    required this.panelHigh,
    required this.hairline,
    required this.hairlineSoft,
    required this.text,
    required this.textSecondary,
    required this.textMuted,
    required this.signal,
    required this.onSignal,
    required this.onSignalInk,
    required this.vacancyGo,
    required this.vacancyTight,
    required this.vacancyLow,
    required this.notice,
    required this.noticePanel,
    required this.successPanel,
  });

  final bool isDark;

  // Canvas & panels
  final Color canvas;
  final Color panel;
  final Color panelRaised;
  final Color panelHigh;
  final Color hairline;
  final Color hairlineSoft;

  // Ink
  final Color text;
  final Color textSecondary;
  final Color textMuted;

  // Signal (one action colour)
  final Color signal;
  final Color onSignal;

  /// 寫喺 signal 上面嘅文字（淺色 signal 較深 → 用白字）。
  final Color onSignalInk;

  // Data-only colours
  final Color vacancyGo;
  final Color vacancyTight;
  final Color vacancyLow;
  final Color notice;
  final Color noticePanel;
  final Color successPanel;

  static const V2Palette dark = V2Palette(
    isDark: true,
    canvas: Color(0xFF050607),
    panel: Color(0xFF111417),
    panelRaised: Color(0xFF191D21),
    panelHigh: Color(0xFF232930),
    hairline: Color(0xFF262C32),
    hairlineSoft: Color(0xFF1B2025),
    text: Color(0xFFF4F6F7),
    textSecondary: Color(0xFFB8C1C7),
    textMuted: Color(0xFF7E8991),
    signal: Color(0xFFFFC53D),
    onSignal: Color(0xFF1B1300),
    onSignalInk: Color(0xFF1B1300),
    vacancyGo: Color(0xFF3CE08F),
    vacancyTight: Color(0xFFFFD84D),
    vacancyLow: Color(0xFFFF5C6C),
    notice: Color(0xFFFF944D),
    noticePanel: Color(0xFF2A1B0E),
    successPanel: Color(0xFF0F2A1D),
  );

  static const V2Palette light = V2Palette(
    isDark: false,
    canvas: Color(0xFFF2F5F6),
    panel: Color(0xFFFFFFFF),
    panelRaised: Color(0xFFEDF1F4),
    panelHigh: Color(0xFFDFE6EA),
    hairline: Color(0xFFD2DBE0),
    hairlineSoft: Color(0xFFE3E9ED),
    text: Color(0xFF0E1418),
    textSecondary: Color(0xFF3A464D),
    textMuted: Color(0xFF64717A),
    signal: Color(0xFF9C5D00),
    onSignal: Color(0xFFFFFFFF),
    onSignalInk: Color(0xFFFFFFFF),
    vacancyGo: Color(0xFF0A7A4E),
    vacancyTight: Color(0xFF8F6400),
    vacancyLow: Color(0xFFC62835),
    notice: Color(0xFFB0490A),
    noticePanel: Color(0xFFFDEEDF),
    successPanel: Color(0xFFE4F5EC),
  );
}

/// 「夜航儀表」design world（泊得住 2.0）tokens。顏色跟住而家生效嘅 [V2Palette]（深／淺），
/// shape／radius 等常數不變。切換主題時由 root 呼叫 [V2.apply]，再 rebuild 成棵樹。
class V2 {
  V2._();

  static const String appTitle = '泊得住 2.0';

  static V2Palette _p = V2Palette.dark;

  static V2Palette get palette => _p;

  static bool get isDark => _p.isDark;

  static void apply(V2Palette p) {
    _p = p;
  }

  // Canvas & panels
  static Color get canvas => _p.canvas;
  static Color get panel => _p.panel;
  static Color get panelRaised => _p.panelRaised;
  static Color get panelHigh => _p.panelHigh;
  static Color get hairline => _p.hairline;
  static Color get hairlineSoft => _p.hairlineSoft;

  // Ink
  static Color get text => _p.text;
  static Color get textSecondary => _p.textSecondary;
  static Color get textMuted => _p.textMuted;

  // Signal (one action colour)
  static Color get signal => _p.signal;
  static Color get onSignal => _p.onSignal;
  static Color get onSignalInk => _p.onSignalInk;

  // Data-only colours
  static Color get vacancyGo => _p.vacancyGo;
  static Color get vacancyTight => _p.vacancyTight;
  static Color get vacancyLow => _p.vacancyLow;
  static Color get notice => _p.notice;
  static Color get noticePanel => _p.noticePanel;
  static Color get successPanel => _p.successPanel;

  // Shape
  static const double rPanel = 28;
  static const double rCard = 22;
  static const double rControl = 16;

  static const List<BoxShadow> floatShadow = [
    BoxShadow(color: Color(0x73000000), blurRadius: 24, offset: Offset(0, 10)),
  ];
}

ThemeData buildV2Theme({V2Palette? palette}) {
  final p = palette ?? V2.palette;
  final dark = p.isDark;
  final scheme = ColorScheme(
    brightness: dark ? Brightness.dark : Brightness.light,
    primary: p.signal,
    onPrimary: p.onSignalInk,
    primaryContainer: dark ? const Color(0xFF3D2E0A) : const Color(0xFFFFE2B8),
    onPrimaryContainer: dark ? const Color(0xFFFFE2A1) : const Color(0xFF2E1A00),
    secondary: p.textSecondary,
    onSecondary: dark ? const Color(0xFF101417) : const Color(0xFFFFFFFF),
    secondaryContainer: p.panelHigh,
    onSecondaryContainer: p.text,
    tertiary: p.vacancyGo,
    onTertiary: dark ? const Color(0xFF002013) : const Color(0xFFFFFFFF),
    error: p.notice,
    onError: dark ? const Color(0xFF240F00) : const Color(0xFFFFFFFF),
    surface: p.canvas,
    onSurface: p.text,
    onSurfaceVariant: p.textSecondary,
    surfaceContainerLowest: p.canvas,
    surfaceContainerLow: p.panel,
    surfaceContainer: p.panel,
    surfaceContainerHigh: p.panelRaised,
    surfaceContainerHighest: p.panelHigh,
    outline: p.hairline,
    outlineVariant: p.hairlineSoft,
    surfaceTint: Colors.transparent,
    shadow: Colors.black,
    scrim: Colors.black,
    inverseSurface: p.text,
    onInverseSurface: p.canvas,
    inversePrimary: p.signal,
  );

  const pill = StadiumBorder();
  final pillButton = ButtonStyle(
    minimumSize: const WidgetStatePropertyAll(Size(64, 52)),
    padding: const WidgetStatePropertyAll(EdgeInsets.symmetric(horizontal: 26)),
    shape: const WidgetStatePropertyAll(pill),
    textStyle: const WidgetStatePropertyAll(
      TextStyle(fontSize: 16, fontWeight: FontWeight.w700, letterSpacing: 0.1),
    ),
  );

  return ThemeData(
    useMaterial3: true,
    brightness: dark ? Brightness.dark : Brightness.light,
    colorScheme: scheme,
    scaffoldBackgroundColor: p.canvas,
    splashFactory: InkSparkle.splashFactory,
    textTheme: TextTheme(
      headlineMedium: TextStyle(fontSize: 26, fontWeight: FontWeight.w800, color: p.text, letterSpacing: -0.3, height: 1.2),
      headlineSmall: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: p.text, letterSpacing: -0.2, height: 1.25),
      titleLarge: TextStyle(fontSize: 19, fontWeight: FontWeight.w700, color: p.text),
      titleMedium: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: p.text),
      bodyLarge: TextStyle(fontSize: 16, color: p.text, height: 1.45),
      bodyMedium: TextStyle(fontSize: 14, color: p.textSecondary, height: 1.45),
      bodySmall: TextStyle(fontSize: 12.5, color: p.textMuted, height: 1.4),
      labelLarge: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: p.text),
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: p.canvas,
      foregroundColor: p.text,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: p.text),
      iconTheme: IconThemeData(color: p.text),
    ),
    filledButtonTheme: FilledButtonThemeData(style: pillButton),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: pillButton.copyWith(
        foregroundColor: WidgetStatePropertyAll(p.text),
        side: WidgetStatePropertyAll(BorderSide(color: p.hairline, width: 1.2)),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: ButtonStyle(
        shape: const WidgetStatePropertyAll(pill),
        textStyle: const WidgetStatePropertyAll(TextStyle(fontSize: 14.5, fontWeight: FontWeight.w700)),
        foregroundColor: WidgetStatePropertyAll(p.signal),
      ),
    ),
    dividerTheme: DividerThemeData(color: p.hairlineSoft, thickness: 1, space: 1),
    listTileTheme: ListTileThemeData(
      textColor: p.text,
      iconColor: p.textSecondary,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(18))),
    ),
    radioTheme: RadioThemeData(
      fillColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? p.signal : p.textMuted,
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? p.onSignalInk : p.textMuted,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? p.signal : p.panelHigh,
      ),
      trackOutlineColor: const WidgetStatePropertyAll(Colors.transparent),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: p.panelRaised,
      hintStyle: TextStyle(color: p.textMuted, fontSize: 16),
      counterStyle: TextStyle(color: p.textMuted, fontSize: 11.5),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(V2.rControl), borderSide: BorderSide.none),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(V2.rControl), borderSide: BorderSide.none),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(V2.rControl),
        borderSide: BorderSide(color: p.signal, width: 1.4),
      ),
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: p.panel,
      modalBackgroundColor: p.panel,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      dragHandleColor: p.hairline,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(V2.rPanel))),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: p.panelRaised,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(V2.rPanel)),
      titleTextStyle: TextStyle(fontSize: 21, fontWeight: FontWeight.w800, color: p.text),
      contentTextStyle: TextStyle(fontSize: 15, color: p.textSecondary, height: 1.55),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: p.panelHigh,
      contentTextStyle: TextStyle(color: p.text, fontSize: 14.5),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    progressIndicatorTheme: ProgressIndicatorThemeData(color: p.signal),
  );
}
