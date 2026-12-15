import 'package:flutter/material.dart';

/// 「夜航儀表」design world（泊得住 2.0）：
/// 純黑底、全幅地圖、石墨色儀表面板、單一 signal 琥珀色做動作，
/// 綠／黃／紅只留俾空位數據；大圓角面板 + hairline 邊，tonal 層次唔靠重陰影。
class V2 {
  V2._();

  static const String appTitle = '泊得住 2.0';

  // Canvas & panels
  static const Color canvas = Color(0xFF050607);
  static const Color panel = Color(0xFF111417);
  static const Color panelRaised = Color(0xFF191D21);
  static const Color panelHigh = Color(0xFF232930);
  static const Color hairline = Color(0xFF262C32);
  static const Color hairlineSoft = Color(0xFF1B2025);

  // Ink
  static const Color text = Color(0xFFF4F6F7);
  static const Color textSecondary = Color(0xFFB8C1C7);
  static const Color textMuted = Color(0xFF7E8991);

  // Signal (one action colour)
  static const Color signal = Color(0xFFFFC53D);
  static const Color onSignal = Color(0xFF1B1300);

  // Data-only colours
  static const Color vacancyGo = Color(0xFF3CE08F);
  static const Color vacancyTight = Color(0xFFFFD84D);
  static const Color vacancyLow = Color(0xFFFF5C6C);
  static const Color notice = Color(0xFFFF944D);
  static const Color noticePanel = Color(0xFF2A1B0E);
  static const Color successPanel = Color(0xFF0F2A1D);

  // Shape
  static const double rPanel = 28;
  static const double rCard = 22;
  static const double rControl = 16;

  static const List<BoxShadow> floatShadow = [
    BoxShadow(color: Color(0x73000000), blurRadius: 24, offset: Offset(0, 10)),
  ];
}

ThemeData buildV2Theme() {
  const scheme = ColorScheme.dark(
    primary: V2.signal,
    onPrimary: V2.onSignal,
    primaryContainer: Color(0xFF3D2E0A),
    onPrimaryContainer: Color(0xFFFFE2A1),
    secondary: V2.textSecondary,
    onSecondary: Color(0xFF101417),
    secondaryContainer: V2.panelHigh,
    onSecondaryContainer: V2.text,
    tertiary: V2.vacancyGo,
    onTertiary: Color(0xFF002013),
    surface: V2.canvas,
    onSurface: V2.text,
    onSurfaceVariant: V2.textSecondary,
    surfaceContainerLowest: V2.canvas,
    surfaceContainerLow: V2.panel,
    surfaceContainer: V2.panel,
    surfaceContainerHigh: V2.panelRaised,
    surfaceContainerHighest: V2.panelHigh,
    outline: V2.hairline,
    outlineVariant: V2.hairlineSoft,
    error: V2.notice,
    onError: Color(0xFF240F00),
    surfaceTint: Colors.transparent,
  );

  const pill = StadiumBorder();
  const pillButton = ButtonStyle(
    minimumSize: WidgetStatePropertyAll(Size(64, 52)),
    padding: WidgetStatePropertyAll(EdgeInsets.symmetric(horizontal: 26)),
    shape: WidgetStatePropertyAll(pill),
    textStyle: WidgetStatePropertyAll(
      TextStyle(fontSize: 16, fontWeight: FontWeight.w700, letterSpacing: 0.1),
    ),
  );

  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: scheme,
    scaffoldBackgroundColor: V2.canvas,
    splashFactory: InkSparkle.splashFactory,
    textTheme: const TextTheme(
      headlineMedium: TextStyle(fontSize: 26, fontWeight: FontWeight.w800, color: V2.text, letterSpacing: -0.3, height: 1.2),
      headlineSmall: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: V2.text, letterSpacing: -0.2, height: 1.25),
      titleLarge: TextStyle(fontSize: 19, fontWeight: FontWeight.w700, color: V2.text),
      titleMedium: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: V2.text),
      bodyLarge: TextStyle(fontSize: 16, color: V2.text, height: 1.45),
      bodyMedium: TextStyle(fontSize: 14, color: V2.textSecondary, height: 1.45),
      bodySmall: TextStyle(fontSize: 12.5, color: V2.textMuted, height: 1.4),
      labelLarge: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: V2.text),
    ),
    appBarTheme: const AppBarTheme(
      backgroundColor: V2.canvas,
      foregroundColor: V2.text,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: V2.text),
      iconTheme: IconThemeData(color: V2.text),
    ),
    filledButtonTheme: FilledButtonThemeData(style: pillButton),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: pillButton.copyWith(
        foregroundColor: const WidgetStatePropertyAll(V2.text),
        side: const WidgetStatePropertyAll(BorderSide(color: V2.hairline, width: 1.2)),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: ButtonStyle(
        shape: const WidgetStatePropertyAll(pill),
        textStyle: const WidgetStatePropertyAll(TextStyle(fontSize: 14.5, fontWeight: FontWeight.w700)),
        foregroundColor: const WidgetStatePropertyAll(V2.signal),
      ),
    ),
    dividerTheme: const DividerThemeData(color: V2.hairlineSoft, thickness: 1, space: 1),
    listTileTheme: const ListTileThemeData(
      textColor: V2.text,
      iconColor: V2.textSecondary,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(18))),
    ),
    radioTheme: RadioThemeData(
      fillColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? V2.signal : V2.textMuted,
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? V2.onSignal : V2.textMuted,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? V2.signal : V2.panelHigh,
      ),
      trackOutlineColor: const WidgetStatePropertyAll(Colors.transparent),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: V2.panelRaised,
      hintStyle: const TextStyle(color: V2.textMuted, fontSize: 16),
      counterStyle: const TextStyle(color: V2.textMuted, fontSize: 11.5),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(V2.rControl), borderSide: BorderSide.none),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(V2.rControl), borderSide: BorderSide.none),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(V2.rControl),
        borderSide: const BorderSide(color: V2.signal, width: 1.4),
      ),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: V2.panel,
      modalBackgroundColor: V2.panel,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      dragHandleColor: V2.hairline,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(V2.rPanel))),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: V2.panelRaised,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(V2.rPanel)),
      titleTextStyle: const TextStyle(fontSize: 21, fontWeight: FontWeight.w800, color: V2.text),
      contentTextStyle: const TextStyle(fontSize: 15, color: V2.textSecondary, height: 1.55),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: V2.panelHigh,
      contentTextStyle: const TextStyle(color: V2.text, fontSize: 14.5),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: V2.signal),
  );
}
