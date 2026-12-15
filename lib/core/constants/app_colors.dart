import 'package:flutter/material.dart';

/// 深色駕駛 HUD + Google Maps／Material 3 形狀 token。舊有名稱保留，其他檔案唔使自己拼色。
class AppColors {
  static const Color cardBackground = Color(0xCC121212);
  static const Color cardBackgroundSolid = Color(0xFF121212);
  static const int cardBlurRadiusMin = 12;
  static const int cardBlurRadiusMax = 16;

  static const Color greySteady = Color(0xFFB0BEC5);
  static const Color greyBreathing = Color(0xFF90A4AE);
  static const Color amberSteady = Color(0xFFFFB300);
  static const Color alertBreathing = Color(0xFFFF6D00);

  static const Color statusVacancyGreen = Color(0xFF00E676);
  static const Color statusVacancyYellow = Color(0xFFFFEA00);
  static const Color statusVacancyRed = Color(0xFFFF1744);

  static const Color surface = Color(0xFF000000);
  static const Color textPrimary = Color(0xFFFFFFFF);
  static const Color textSecondary = Color(0xFFE0E0E0);

  // ── Google Maps／Material 3 tokens ─────────────────────────────
  /// 浮喺地圖上面嘅卡片、搜尋欄、底部列（Google Maps 深色模式）。
  static const Color surfaceContainer = Color(0xFF1B1D1F);
  static const Color surfaceContainerHigh = Color(0xFF26292C);
  static const Color surfaceContainerHighest = Color(0xFF32363A);
  static const Color outline = Color(0xFF3C4043);
  static const Color outlineVariant = Color(0xFF2A2E31);
  static const Color textTertiary = Color(0xFF9AA0A6);
  static const Color onAmber = Color(0xFF1F1400);

  static const Color navBarBackground = Color(0xFF0D0E10);

  static const double radiusCard = 20;
  static const double radiusSheet = 24;
  static const double radiusControl = 16;
  static const double radiusPill = 999;

  static const List<BoxShadow> floatingShadow = [
    BoxShadow(color: Color(0x66000000), blurRadius: 16, offset: Offset(0, 4)),
  ];
}
