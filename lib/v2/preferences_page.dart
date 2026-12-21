import 'dart:async';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/platform/trip_permissions.dart';
import 'package:copilot/core/preferences/preference_manager.dart';
import 'package:copilot/core/voice/hotword_ui_state.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'theme.dart';
import 'widgets.dart';

const _preferenceItems = <(DriverPreference, String, IconData, String)>[
  (DriverPreference.indoorOnly, '只揀室內停車場', Icons.home_work_rounded, '唔會推介咪錶位，只睇停車場。'),
  (DriverPreference.smartHybrid, '智能混合（預設）', Icons.auto_awesome_rounded, '冇特別偏好，跟綜合評分排序。'),
  (DriverPreference.metersFocus, '咪錶優先', Icons.local_parking_rounded, '優先排咪錶位，其次先睇停車場。'),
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
    HotwordUiState.instance.addListener(_onHotwordChanged);
    unawaited(HotwordUiState.instance.refresh());
  }

  @override
  void dispose() {
    HotwordUiState.instance.removeListener(_onHotwordChanged);
    super.dispose();
  }

  void _onHotwordChanged() {
    if (mounted) setState(() {});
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
    unawaited(HotwordUiState.instance.refresh());
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    Theme.of(context); // 主題切換時成頁跟住 rebuild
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
                      contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 2),
                      secondary: Container(
                        width: 40,
                        height: 40,
                        decoration: BoxDecoration(color: V2.panelRaised, shape: BoxShape.circle),
                        child: Icon(item.$3, size: 20, color: V2.textSecondary),
                      ),
                      title: Text(item.$2, style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                      subtitle: Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(item.$4, style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.35)),
                      ),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                SwitchListTile(
                  key: const Key('pref_hotword'),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 18),
                  title: Text('本程熱詞「泊車助手」', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                  subtitle: Text(_hotwordSubtitle(HotwordUiState.instance), style: TextStyle(color: V2.textMuted, fontSize: 12.5)),
                  value: _preferences.hotwordEnabled,
                  onChanged: (enabled) => unawaited(_toggleHotword(enabled)),
                ),
                if (HotwordUiState.instance.modelDownloading)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(18, 0, 18, 12),
                    child: Column(
                      key: const Key('hotword_model_downloading'),
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        LinearProgressIndicator(
                          key: const Key('hotword_model_progress'),
                          value: HotwordUiState.instance.progress > 0 ? HotwordUiState.instance.progress : null,
                        ),
                        const SizedBox(height: 6),
                        Text(
                          '下載熱詞模型中… ${(HotwordUiState.instance.progress * 100).round()}%（約 240MB，之後離線可用）',
                          key: const Key('hotword_model_status'),
                          style: TextStyle(color: V2.textMuted, fontSize: 12),
                        ),
                      ],
                    ),
                  ),
                if (HotwordUiState.instance.model == 'ERROR')
                  Padding(
                    padding: const EdgeInsets.fromLTRB(18, 0, 10, 8),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            '熱詞模型下載失敗${HotwordUiState.instance.error == null ? '' : '（${HotwordUiState.instance.error}）'}，請檢查網絡再試。',
                            key: const Key('hotword_model_status'),
                            style: TextStyle(color: V2.textMuted, fontSize: 12),
                          ),
                        ),
                        TextButton(
                          key: const Key('hotword_model_retry'),
                          onPressed: () => unawaited(HotwordUiState.instance.retryModelDownload()),
                          child: const Text('重試'),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

String _hotwordSubtitle(HotwordUiState state) {
  if (state.modelDownloading) return '首次啟用會下載熱詞模型（約 240MB），之後離線用';
  if (state.model == 'ERROR') return '熱詞模型下載失敗';
  if (state.model == 'READY') return '已下載熱詞模型，可以喺度開關本程語音熱詞';
  return '可以喺度開關本程語音熱詞（首次啟用會下載模型，約 240MB）';
}
