import 'dart:async';

import 'package:copilot/app/app_mode.dart';
import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/demo/utility_demo_scenarios.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/platform/trip_permissions.dart';
import 'package:copilot/core/utility/utility_models.dart';
import 'package:copilot/core/voice/wake_word_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'theme.dart';
import 'theme_controller.dart';
import 'tutorial_page.dart';
import 'widgets.dart';

/// 設定頁：DEMO 模式、權限狀態（可刷新／請求）、新手教學入口、原生診斷。
class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key});

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  final TripPermissionPort _permPort = TripPermissionPort();
  PermissionSnapshot? _perms;
  String? _permissionStatus;
  String _nativeState = '';
  String _nativeDataJson = '';
  UtilityManifestInfo? _utilityManifest;
  bool _checkingManifest = false;
  String? _manifestCheckNote;
  UtilityDemoRunResult? _demoResult;
  bool _runningDemo = false;

  @override
  void initState() {
    super.initState();
    OverlayChannel.attach();
    OverlayChannel.tripStateListeners.add(_onNative);
    unawaited(_refresh());
    unawaited(_loadUtilityManifest());
    unawaited(TripRuntime.instance.refreshWakeWordState());
  }

  Future<void> _loadUtilityManifest() async {
    try {
      final info = await TripRuntime.instance.utilityStore.loadManifest();
      if (mounted) setState(() => _utilityManifest = info);
    } catch (_) {}
  }

  Future<void> _checkManifest() async {
    if (_checkingManifest) return;
    setState(() => _checkingManifest = true);
    try {
      final online = TripRuntime.instance.controller?.network.isOnline() ?? true;
      final res = await TripRuntime.instance.utilityStore.checkManifestUpdateInBackground(
        isOnline: online,
      );
      final latest = await TripRuntime.instance.utilityStore.loadManifest();
      if (!mounted) return;
      setState(() {
        _utilityManifest = latest;
        _manifestCheckNote = res.checked
            ? (res.updateAvailable ? '偵測到新版本：${res.remoteVersionLabel ?? ''}' : '已是最新版本')
            : '略過檢查（${res.skippedReason ?? 'offline'}）';
      });
    } finally {
      if (mounted) setState(() => _checkingManifest = false);
    }
  }

  Future<void> _setCloudOnlyVoiceTest(bool enabled) async {
    final ok = await TripRuntime.instance.setCloudOnlyVoiceTest(enabled);
    if (!mounted) return;
    if (!ok) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Release 版停用純雲端語音測試開關')),
      );
    }
    setState(() {});
  }

  Future<void> _runUtilityDemo(UtilityDemoScenarioId id) async {
    if (_runningDemo) return;
    setState(() => _runningDemo = true);
    try {
      final runner = UtilityDemoRunner(TripRuntime.instance.utilityStore);
      final result = await runner.run(id);
      if (!mounted) return;
      setState(() => _demoResult = result);
      final controller = TripRuntime.instance.controller;
      if (controller != null && controller.tripRunning && result.primaryDiversion != null) {
        if (id == UtilityDemoScenarioId.toiletDiversionRestore &&
            (controller.tsm.destinationName == null || controller.tsm.destinationName!.isEmpty)) {
          controller.lockDestinationAt(
            UtilityDemoRunner.sampleOriginDestination,
            UtilityDemoRunner.sampleOriginDestLat,
            UtilityDemoRunner.sampleOriginDestLng,
            autoPrefetch: false,
          );
        }
        controller.armPendingDiversion(result.primaryDiversion!, speakCue: false);
      }
    } finally {
      if (mounted) setState(() => _runningDemo = false);
    }
  }

  @override
  void dispose() {
    OverlayChannel.tripStateListeners.remove(_onNative);
    super.dispose();
  }

  void _onNative(String state, String dataJson) {
    if (mounted) {
      setState(() {
        _nativeState = state;
        _nativeDataJson = dataJson;
      });
    }
  }

  Future<void> _refresh() async {
    final snap = await _permPort.states();
    if (mounted) setState(() => _perms = snap);
    Object? status;
    try {
      status = await OverlayChannel.getPermissionStatus();
    } on PlatformException catch (error) {
      status = error.message;
    } on MissingPluginException {
      status = '（呢個環境冇原生權限通道）';
    }
    if (!mounted) return;
    setState(() => _permissionStatus = '${status ?? '—'}');
  }

  Future<void> _setDemo(bool demo) async {
    final ok = await TripRuntime.instance.setMode(demo ? AppRunMode.demo : AppRunMode.normal);
    if (!mounted) return;
    if (!ok) {
      final reason = !TripRuntime.instance.demoAllowed ? 'Release 版只可以用正常模式' : '行程進行中唔可以切換模式';
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(reason)));
    }
    setState(() {});
  }

  Future<void> _setTagDemo(bool enabled) async {
    final ok = await TripRuntime.instance.setTagDemoEnabled(enabled);
    if (!mounted) return;
    if (!ok) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Release 版停用示範標籤')));
    }
    setState(() {});
  }

  Future<void> _request(TripPermissionKind kind) async {
    final info = (_perms ?? await _permPort.states())[kind];
    if (info.needsSettings) {
      await _permPort.openAppSettings();
    } else {
      await _permPort.request(kind);
    }
    await _refresh();
    final controller = TripRuntime.instance.controller;
    if (kind == TripPermissionKind.microphone && controller != null && controller.tripRunning) {
      controller.updateVoiceCapability(
        deriveVoiceCapability(
          await _permPort.voiceFacts(),
          userVoiceEnabled: TripRuntime.instance.preferences.hotwordEnabled,
        ),
      );
    }
  }

  Future<void> _setWakeWordMode(WakeWordEngineMode mode) async {
    final status = await TripRuntime.instance.setWakeWordMode(mode);
    if (!mounted) return;
    if (status.fellBackToOff) {
      final reason = status.reasonFor(mode) ?? '未就緒';
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('${mode.label} 未就緒，已退回關閉／撳掣：$reason')),
      );
    }
    setState(() {});
  }

  Widget _wakeWordSection() {
    return V2Panel(
      key: const Key('wakeword_settings_panel'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.record_voice_over_rounded, size: 18, color: V2.textSecondary),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  '喚醒詞引擎（"Hey Parking"）',
                  style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          ValueListenableBuilder<WakeWordEngineMode>(
            valueListenable: TripRuntime.instance.wakeWordModeNotifier,
            builder: (context, selectedMode, _) => Row(
              key: const Key('wakeword_mode_selector'),
              children: [
                for (final mode in WakeWordEngineMode.values) ...[
                  if (mode != WakeWordEngineMode.values.first) const SizedBox(width: 8),
                  Expanded(
                    child: _WakeWordChoice(
                      choiceKey: Key('wakeword_mode_${mode.wireName}'),
                      label: mode.label,
                      selected: selectedMode == mode,
                      onTap: () => unawaited(_setWakeWordMode(mode)),
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 10),
          ValueListenableBuilder<WakeWordStatus>(
            valueListenable: TripRuntime.instance.wakeWordStatusNotifier,
            builder: (context, status, _) {
              final activeReason = status.reasonFor(status.configuredMode);
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    key: const Key('wakeword_readiness_badges'),
                    spacing: 8,
                    runSpacing: 6,
                    children: [
                      V2Pill(
                        key: const Key('wakeword_badge_porcupine'),
                        label: status.porcupineReady ? 'Porcupine: 就緒' : 'Porcupine: 未就緒',
                        foreground: status.porcupineReady ? V2.vacancyGo : V2.textMuted,
                        background: status.porcupineReady ? V2.successPanel : V2.panelRaised,
                        borderColor: status.porcupineReady ? V2.vacancyGo : V2.hairline,
                      ),
                      V2Pill(
                        key: const Key('wakeword_badge_sherpa_onnx'),
                        label: status.sherpaReady ? 'Sherpa-ONNX: 就緒' : 'Sherpa-ONNX: 未就緒',
                        foreground: status.sherpaReady ? V2.vacancyGo : V2.textMuted,
                        background: status.sherpaReady ? V2.successPanel : V2.panelRaised,
                        borderColor: status.sherpaReady ? V2.vacancyGo : V2.hairline,
                      ),
                    ],
                  ),
                  if (status.fellBackToOff || (activeReason != null && activeReason.isNotEmpty)) ...[
                    const SizedBox(height: 8),
                    Text(
                      status.fellBackToOff
                          ? '已安全退回關閉／撳掣：${activeReason ?? '引擎未就緒'}'
                          : activeReason!,
                      key: const Key('wakeword_unavailable_note'),
                      style: TextStyle(color: V2.notice, fontSize: 12, height: 1.35),
                    ),
                  ],
                ],
              );
            },
          ),
          const SizedBox(height: 4),
          const Divider(),
          ValueListenableBuilder<List<WakeWordTelemetryEntry>>(
            valueListenable: TripRuntime.instance.wakeWordTelemetryNotifier,
            builder: (context, entries, _) => ExpansionTile(
              key: const Key('wakeword_telemetry_panel'),
              shape: const RoundedRectangleBorder(),
              collapsedShape: const RoundedRectangleBorder(),
              tilePadding: EdgeInsets.zero,
              childrenPadding: const EdgeInsets.only(bottom: 8),
              iconColor: V2.textSecondary,
              collapsedIconColor: V2.textMuted,
              title: Text(
                '觸發延遲與分數記錄（${entries.length}）',
                style: TextStyle(color: V2.text, fontSize: 13.5, fontWeight: FontWeight.w600),
              ),
              trailing: TextButton(
                key: const Key('wakeword_telemetry_clear_btn'),
                onPressed: entries.isEmpty
                    ? null
                    : () => unawaited(TripRuntime.instance.clearWakeWordTelemetry()),
                child: const Text('清除'),
              ),
              children: entries.isEmpty
                  ? [
                      Align(
                        alignment: Alignment.centerLeft,
                        child: Text(
                          '暫時未有喚醒詞觸發記錄',
                          style: TextStyle(color: V2.textMuted, fontSize: 12),
                        ),
                      ),
                    ]
                  : [
                      for (var i = 0; i < entries.length; i++)
                        Padding(
                          key: Key('wakeword_telemetry_item_$i'),
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Text(
                              '${entries[i].mode.label} · ${entries[i].outcome} · 偵測 ${entries[i].detectLatencyMs}ms · 響鈴→STT ${entries[i].chimeToSttMs}ms'
                              '${entries[i].score != null ? ' · 分數 ${entries[i].score!.toStringAsFixed(2)}' : ''}'
                              '${entries[i].detail != null && entries[i].detail!.isNotEmpty ? ' · ${entries[i].detail}' : ''}',
                              style: TextStyle(color: V2.textMuted, fontSize: 11.5, height: 1.35),
                            ),
                          ),
                        ),
                    ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _permissionRow(TripPermissionKind kind) {
    final info = _perms?[kind];
    final subtitle = info == null ? '撳上面重新檢查' : permissionStateLabel(info);
    final explain = switch (kind) {
      TripPermissionKind.location => '用嚟計目的地距離同推介停車場；冇就開唔到行程。',
      TripPermissionKind.notifications => '行程提示；拒絕都照開程。',
      TripPermissionKind.bluetooth => '偵測車機藍牙斷開＝熄匙。冇藍牙就唔會自動出現「可能已泊入」。',
      TripPermissionKind.microphone => '語音指令；冇就照用語音提示＋手動掣。',
    };
    final icon = switch (kind) {
      TripPermissionKind.location => Icons.my_location_rounded,
      TripPermissionKind.notifications => Icons.notifications_rounded,
      TripPermissionKind.bluetooth => Icons.bluetooth_rounded,
      TripPermissionKind.microphone => Icons.mic_rounded,
    };
    final actionable = info != null && !info.granted && info.state != PermissionState.notApplicable;
    return ListTile(
      key: Key('perm_row_${kind.name}'),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 3),
      leading: Container(
        width: 42,
        height: 42,
        decoration: BoxDecoration(
          color: (info?.granted ?? false) ? V2.signal.withValues(alpha: 0.14) : V2.panelRaised,
          shape: BoxShape.circle,
        ),
        child: Icon(icon, size: 21, color: (info?.granted ?? false) ? V2.signal : V2.textSecondary),
      ),
      title: Text(permissionLabel(kind), style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
      subtitle: Padding(
        padding: const EdgeInsets.only(top: 2),
        child: Text('$subtitle｜$explain', style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4)),
      ),
      trailing: actionable
          ? FilledButton.tonal(
              key: Key('perm_action_${kind.name}'),
              style: FilledButton.styleFrom(
                minimumSize: const Size(0, 40),
                padding: const EdgeInsets.symmetric(horizontal: 18),
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                shape: const StadiumBorder(),
                backgroundColor: V2.signal,
                foregroundColor: V2.onSignal,
                textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w800),
              ),
              onPressed: () => unawaited(_request(kind)),
              child: Text(info.needsSettings ? '系統設定' : '允許'),
            )
          : (info?.granted ?? false)
              ? Icon(Icons.check_circle_rounded, key: Key('perm_granted_${kind.name}'), color: V2.vacancyGo, size: 22)
              : null,
    );
  }

  Widget _permSummaryPill(PermissionSnapshot snap) {
    if (snap[TripPermissionKind.location].granted) {
      return V2Pill(
        key: const Key('perm_summary_pill'),
        label: '必要權限已齊',
        foreground: V2.vacancyGo,
        background: V2.successPanel,
        borderColor: V2.vacancyGo,
        leading: Icon(Icons.check_circle_rounded, size: 14, color: V2.vacancyGo),
      );
    }
    return V2Pill(
      key: const Key('perm_summary_pill'),
      label: '仲欠：精確位置',
      foreground: V2.notice,
      background: V2.noticePanel,
      borderColor: V2.notice,
      leading: Icon(Icons.warning_amber_rounded, size: 14, color: V2.notice),
    );
  }

  @override
  Widget build(BuildContext context) {
    Theme.of(context); // 主題切換時成頁跟住 rebuild
    final info = TripRuntime.instance.modeInfo;
    return Scaffold(
      backgroundColor: V2.canvas,
      appBar: AppBar(title: const Text('設定')),
      body: ListView(
        key: const Key('settings_page'),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
        children: [
          // 外觀：跟隨系統（預設）／深色／淺色
          V2Panel(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(Icons.contrast_rounded, size: 18, color: V2.textSecondary),
                    const SizedBox(width: 8),
                    Text('外觀', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  ],
                ),
                const SizedBox(height: 10),
                ValueListenableBuilder<V2ThemePref>(
                  valueListenable: V2ThemeController.instance,
                  builder: (context, pref, _) => Row(
                    children: [
                      for (final option in V2ThemePref.values) ...[
                        if (option != V2ThemePref.values.first) const SizedBox(width: 8),
                        Expanded(
                          child: _ThemeChoice(
                            choiceKey: Key('theme_mode_${option.wire}'),
                            pref: option,
                            selected: pref == option,
                            onTap: () => V2ThemeController.instance.setPref(option),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),
          V2Panel(
            padding: const EdgeInsets.only(top: 16, bottom: 4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 0, 18, 6),
                  child: ModeBadge(key: const Key('settings_mode_marker'), marker: info.marker, demo: info.isDemo),
                ),
                SwitchListTile(
                  key: const Key('demo_mode_switch'),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 18),
                  title: Text('DEMO 模式', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                  subtitle: Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(
                      info.demoAllowed ? '示範數據＋模擬導航；流程同正常模式一樣。行程中唔可以切換。' : 'Release 版一律正常模式（即時數據）',
                      style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
                    ),
                  ),
                  value: info.isDemo,
                  onChanged: info.demoAllowed ? (v) => unawaited(_setDemo(v)) : null,
                ),
                const Divider(indent: 18, endIndent: 18),
                ValueListenableBuilder<bool>(
                  valueListenable: TripRuntime.instance.tagDemoEnabledNotifier,
                  builder: (context, tagDemoRaw, _) {
                    final tagDemoValue = info.demoAllowed && tagDemoRaw;
                    return SwitchListTile(
                      key: const Key('tag_demo_switch'),
                      contentPadding: const EdgeInsets.symmetric(horizontal: 18),
                      title: Text('Tag Demo（示範標籤）', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                      subtitle: Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(
                          info.demoAllowed
                              ? '喺停車場卡疊加 3 級示範標籤（可獨立開關；開啟時回報只入示範紀錄）。'
                              : 'Release 版停用示範標籤',
                          style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
                        ),
                      ),
                      value: tagDemoValue,
                      onChanged: info.demoAllowed ? (v) => unawaited(_setTagDemo(v)) : null,
                    );
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              children: [
                ListTile(
                  key: const Key('settings_permissions'),
                  contentPadding: const EdgeInsets.fromLTRB(16, 0, 8, 0),
                  leading: Icon(Icons.verified_user_rounded, color: V2.textSecondary),
                  title: Text('權限狀態', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  subtitle: Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(_permissionStatus ?? '撳右邊重新檢查', style: TextStyle(color: V2.textMuted, fontSize: 12.5)),
                  ),
                  trailing: IconButton(
                    key: const Key('settings_permissions_refresh'),
                    tooltip: '重新檢查',
                    icon: Icon(Icons.refresh_rounded, color: V2.text),
                    onPressed: () => unawaited(_refresh()),
                  ),
                ),
                const Divider(indent: 16, endIndent: 16),
                ListTile(
                  key: const Key('settings_tutorial'),
                  contentPadding: const EdgeInsets.fromLTRB(16, 0, 12, 0),
                  leading: Icon(Icons.school_rounded, color: V2.textSecondary),
                  title: Text('新手教學與運作模式', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  trailing: Icon(Icons.chevron_right_rounded, color: V2.textMuted),
                  onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const TutorialPage())),
                ),
              ],
            ),
          ),
          const V2GroupLabel('權限'),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (_perms != null && _perms!.nativeAvailable)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
                    child: _permSummaryPill(_perms!),
                  ),
                for (var i = 0; i < TripPermissionKind.values.length; i++) ...[
                  if (i > 0) const Divider(indent: 72, endIndent: 14),
                  _permissionRow(TripPermissionKind.values[i]),
                ],
              ],
            ),
          ),
          const V2GroupLabel('診斷'),
          V2Panel(
            padding: EdgeInsets.zero,
            child: ExpansionTile(
              key: const Key('settings_diagnostics'),
              shape: const RoundedRectangleBorder(),
              collapsedShape: const RoundedRectangleBorder(),
              tilePadding: const EdgeInsets.symmetric(horizontal: 18),
              childrenPadding: const EdgeInsets.fromLTRB(18, 0, 18, 16),
              iconColor: V2.textSecondary,
              collapsedIconColor: V2.textMuted,
              title: Text('原生狀態', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
              subtitle: Text(_nativeState.isEmpty ? '—' : _nativeState, style: TextStyle(color: V2.textMuted, fontSize: 12.5)),
              children: [
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    _nativeDataJson.isEmpty ? '未有原生狀態資料' : _nativeDataJson,
                    style: TextStyle(color: V2.textMuted, fontSize: 11.5, height: 1.4),
                  ),
                ),
              ],
            ),
          ),
          const V2GroupLabel('語音與離線資料集'),
          _wakeWordSection(),
          const SizedBox(height: 12),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              children: [
                ValueListenableBuilder<bool>(
                  valueListenable: TripRuntime.instance.cloudOnlyVoiceTestNotifier,
                  builder: (context, rawValue, _) {
                    final value = info.demoAllowed && rawValue;
                    return SwitchListTile(
                      key: const Key('cloud_only_voice_switch'),
                      contentPadding: const EdgeInsets.symmetric(horizontal: 18),
                      title: Text('純雲端語音判斷（測試）', style: TextStyle(color: V2.text, fontSize: 15.5, fontWeight: FontWeight.w600)),
                      subtitle: Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(
                          info.demoAllowed
                              ? '跳過本機非取消指令／POI 比對，直接交 POST /v1/voice/intent 評估雲端準確度與延遲（取消／靜音仍由 Layer 0 即時攔截）。'
                              : 'Release 版停用測試開關',
                          style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
                        ),
                      ),
                      value: value,
                      onChanged: info.demoAllowed ? (v) => unawaited(_setCloudOnlyVoiceTest(v)) : null,
                    );
                  },
                ),
                const Divider(indent: 18, endIndent: 18),
                ListTile(
                  key: const Key('utility_dataset_info'),
                  contentPadding: const EdgeInsets.fromLTRB(16, 0, 8, 0),
                  leading: Icon(Icons.offline_pin_rounded, color: V2.textSecondary),
                  title: Text('離線公共設施資料集', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  subtitle: Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(
                      _utilityManifest == null
                          ? '載入緊 assets/utility/manifest.json…'
                          : '版本 ${_utilityManifest!.versionLabel} · 共 ${_utilityManifest!.totalRecordCount} 筆（${_utilityManifest!.datasetCount} 類設施）'
                              '${_manifestCheckNote == null ? '' : '\n$_manifestCheckNote'}',
                      style: TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
                    ),
                  ),
                  trailing: IconButton(
                    key: const Key('utility_manifest_check_btn'),
                    tooltip: '檢查 manifest 更新',
                    icon: _checkingManifest
                        ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                        : Icon(Icons.sync_rounded, color: V2.text),
                    onPressed: _checkingManifest ? null : () => unawaited(_checkManifest()),
                  ),
                ),
              ],
            ),
          ),
          if (info.demoAllowed) ...[
            const V2GroupLabel('公共設施與語音示範情境'),
            V2Panel(
              key: const Key('utility_demo_scenarios_panel'),
              padding: const EdgeInsets.fromLTRB(14, 12, 14, 14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final scenario in UtilityDemoScenarioId.values) ...[
                    if (scenario != UtilityDemoScenarioId.values.first) const SizedBox(height: 8),
                    OutlinedButton(
                      key: Key('demo_scenario_${scenario.key}'),
                      style: OutlinedButton.styleFrom(
                        alignment: Alignment.centerLeft,
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                      ),
                      onPressed: _runningDemo ? null : () => unawaited(_runUtilityDemo(scenario)),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            scenario.title,
                            style: TextStyle(color: V2.text, fontSize: 13.5, fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            scenario.subtitle,
                            style: TextStyle(color: V2.textMuted, fontSize: 11.5, height: 1.3),
                          ),
                        ],
                      ),
                    ),
                  ],
                  if (_demoResult != null) ...[
                    const SizedBox(height: 12),
                    Container(
                      key: const Key('demo_scenario_result'),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: V2.panelRaised,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: V2.hairline, width: 1),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            _demoResult!.title,
                            style: TextStyle(color: V2.signal, fontSize: 13, fontWeight: FontWeight.w800),
                          ),
                          const SizedBox(height: 6),
                          for (final line in _demoResult!.summaryLines)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 3),
                              child: Text(
                                line,
                                style: TextStyle(color: V2.text, fontSize: 12.5, height: 1.35),
                              ),
                            ),
                          const SizedBox(height: 6),
                          Text(
                            '口播：${_demoResult!.spokenCue}',
                            style: TextStyle(color: V2.textSecondary, fontSize: 12, height: 1.35),
                          ),
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// 喚醒詞引擎 3 選 1 pill（關閉／撳掣／Porcupine／Sherpa-ONNX）。
class _WakeWordChoice extends StatelessWidget {
  const _WakeWordChoice({
    required this.choiceKey,
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final Key choiceKey;
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final fg = selected ? V2.onSignalInk : V2.textSecondary;
    return Material(
      color: selected ? V2.signal : V2.panelRaised,
      shape: StadiumBorder(side: BorderSide(color: selected ? Colors.transparent : V2.hairline, width: 1)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: choiceKey,
        onTap: onTap,
        child: SizedBox(
          height: 40,
          child: Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: fg, fontSize: 12.5, fontWeight: FontWeight.w800),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// 外觀 3 選 1 pill（跟隨系統／深色／淺色）。
class _ThemeChoice extends StatelessWidget {
  const _ThemeChoice({
    required this.choiceKey,
    required this.pref,
    required this.selected,
    required this.onTap,
  });

  final Key choiceKey;
  final V2ThemePref pref;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final icon = switch (pref) {
      V2ThemePref.system => Icons.brightness_auto_rounded,
      V2ThemePref.dark => Icons.dark_mode_rounded,
      V2ThemePref.light => Icons.light_mode_rounded,
    };
    final fg = selected ? V2.onSignalInk : V2.textSecondary;
    return Material(
      color: selected ? V2.signal : V2.panelRaised,
      shape: StadiumBorder(side: BorderSide(color: selected ? Colors.transparent : V2.hairline, width: 1)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: choiceKey,
        onTap: onTap,
        child: SizedBox(
          height: 44,
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 16, color: fg),
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  pref.label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: fg, fontSize: 13.5, fontWeight: FontWeight.w800),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
