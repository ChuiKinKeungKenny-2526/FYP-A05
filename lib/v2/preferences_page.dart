import 'dart:async';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/platform/trip_permissions.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'theme.dart';
import 'widgets.dart';

const _preferenceItems = <(DriverPreference, String)>[
  (DriverPreference.indoorOnly, '只揀室內停車場'),
  (DriverPreference.smartHybrid, '智能混合（預設）'),
  (DriverPreference.metersFocus, '咪錶優先'),
];

/// 偏好頁：3 個泊車口味（寫 controller.preferenceCode ＋ prefs）＋ 本程熱詞開關。
class PreferencesPage extends StatefulWidget {
  const PreferencesPage({super.key});

  @override
  State<PreferencesPage> createState() => _PreferencesPageState();
}

class _PreferencesPageState extends State<PreferencesPage> {
  PreferenceManager get _preferences => TripRuntime.instance.preferences;

  @override
  void initState() {
    super.initState();
    _preferences.preference = DriverPreference.fromWire(TripRuntime.instance.preferenceCode);
    _preferences.hotwordEnabled = TripRuntime.instance.hotwordEnabled;
  }

  Future<void> _selectPreference(DriverPreference value) async {
    setState(() => _preferences.preference = value);
    try {
      TripRuntime.instance.setPreferenceCode(value.code);
      await _preferences.setPreference(value);
    } on PlatformException {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('請查看主畫面頂部權限狀態橫額。請泊好車後再處理。')));
      }
    } on MissingPluginException {
      _preferences.preference = value;
    }
    if (mounted) setState(() {});
  }

  Future<void> _toggleHotword(bool enabled) async {
    if (enabled) {
      var micGranted = true;
      try {
        micGranted = await OverlayChannel.requestRecordAudioPermission();
      } on PlatformException {
        micGranted = false;
      } on MissingPluginException {
        micGranted = true; // 測試／非 Android 環境：冇原生通道
      }
      if (!micGranted && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('未有咪權限：語音指令用唔到，照用手動掣。')));
      }
    }
    TripRuntime.instance.setHotwordEnabled(enabled);
    try {
      await _preferences.setHotwordEnabled(enabled);
    } on PlatformException {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('請查看主畫面頂部權限狀態橫額。請泊好車後再處理。')));
      }
    } on MissingPluginException {
      _preferences.hotwordEnabled = enabled;
    }
    final controller = TripRuntime.instance.controller;
    if (controller != null && controller.tripRunning) {
      controller.updateVoiceCapability(
        deriveVoiceCapability(await TripPermissionPort().voiceFacts(), userVoiceEnabled: _preferences.hotwordEnabled),
      );
    }
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: V2.canvas,
      appBar: AppBar(title: const Text('偏好')),
      body: ListView(
        key: const Key('preferences_page'),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
        children: [
          const V2GroupLabel('泊車口味'),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: RadioGroup<DriverPreference>(
              groupValue: _preferences.preference,
              onChanged: (value) {
                if (value != null) unawaited(_selectPreference(value));
              },
              child: Column(
                children: [
                  for (final item in _preferenceItems)
                    RadioListTile<DriverPreference>(
                      key: Key('pref_${item.$1.code}'),
                      value: item.$1,
                      controlAffinity: ListTileControlAffinity.trailing,
                      contentPadding: const EdgeInsets.symmetric(horizontal: 18),
                      title: Text(item.$2, style: const TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: SwitchListTile(
              key: const Key('pref_hotword'),
              contentPadding: const EdgeInsets.symmetric(horizontal: 18),
              title: const Text('本程熱詞「泊車助手」', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
              subtitle: const Text('可以喺度開關本程語音熱詞', style: TextStyle(color: V2.textMuted, fontSize: 12.5)),
              value: _preferences.hotwordEnabled,
              onChanged: (enabled) => unawaited(_toggleHotword(enabled)),
            ),
          ),
        ],
      ),
    );
  }
}
