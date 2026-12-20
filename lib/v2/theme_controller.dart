import 'package:copilot/app/trip_runtime.dart';
import 'package:flutter/material.dart';

/// 外觀設定：跟隨系統（預設）／深色／淺色；記住喺 app 本身嘅 prefs（hkp_v2_theme_mode）。
enum V2ThemePref {
  system('system', '跟隨系統'),
  dark('dark', '深色'),
  light('light', '淺色');

  const V2ThemePref(this.wire, this.label);

  final String wire;
  final String label;

  ThemeMode get themeMode => switch (this) {
        V2ThemePref.system => ThemeMode.system,
        V2ThemePref.dark => ThemeMode.dark,
        V2ThemePref.light => ThemeMode.light,
      };

  /// 實際係咪用深色（跟隨系統時睇系統亮度）。
  bool effectiveDark(Brightness platformBrightness) => switch (this) {
        V2ThemePref.dark => true,
        V2ThemePref.light => false,
        V2ThemePref.system => platformBrightness == Brightness.dark,
      };

  static V2ThemePref fromWire(String? raw) => switch (raw) {
        'dark' => V2ThemePref.dark,
        'light' => V2ThemePref.light,
        _ => V2ThemePref.system,
      };
}

class V2ThemeController extends ValueNotifier<V2ThemePref> {
  V2ThemeController._() : super(V2ThemePref.system);

  static final V2ThemeController instance = V2ThemeController._();

  static const String prefKey = 'hkp_v2_theme_mode';

  bool _loaded = false;

  /// 開機讀返上次選擇（冇／失敗＝跟隨系統）。只讀一次。
  Future<void> load() async {
    if (_loaded) return;
    _loaded = true;
    try {
      final prefs = await TripRuntime.instance.platform?.prefsLoad();
      value = V2ThemePref.fromWire(prefs?[prefKey]);
    } catch (_) {
      // 測試／冇原生通道：保持預設跟隨系統。
    }
  }

  void setPref(V2ThemePref pref) {
    if (value == pref) return;
    value = pref;
    try {
      TripRuntime.instance.platform?.prefsPut(prefKey, pref.wire);
    } catch (_) {
      // 持久化失敗唔影響今次切換。
    }
  }

  /// 實際係咪用深色（跟隨系統時睇系統亮度）。
  bool effectiveDark(Brightness platformBrightness) => switch (value) {
        V2ThemePref.dark => true,
        V2ThemePref.light => false,
        V2ThemePref.system => platformBrightness == Brightness.dark,
      };
}
