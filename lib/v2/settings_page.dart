import 'dart:async';

import 'package:copilot/app/app_mode.dart';
import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/platform/trip_permissions.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'theme.dart';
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

  @override
  void initState() {
    super.initState();
    OverlayChannel.attach();
    OverlayChannel.tripStateListeners.add(_onNative);
    unawaited(_refresh());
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
      title: Text(permissionLabel(kind), style: const TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
      subtitle: Padding(
        padding: const EdgeInsets.only(top: 2),
        child: Text('$subtitle｜$explain', style: const TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4)),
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
          : null,
    );
  }

  @override
  Widget build(BuildContext context) {
    final info = TripRuntime.instance.modeInfo;
    return Scaffold(
      backgroundColor: V2.canvas,
      appBar: AppBar(title: const Text('設定')),
      body: ListView(
        key: const Key('settings_page'),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
        children: [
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
                  title: const Text('DEMO 模式', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                  subtitle: Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(
                      info.demoAllowed ? '示範數據＋模擬導航；流程同正常模式一樣。行程中唔可以切換。' : 'Release 版一律正常模式（即時數據）',
                      style: const TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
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
                      title: const Text('Tag Demo（示範標籤）', style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w600)),
                      subtitle: Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(
                          info.demoAllowed
                              ? '喺停車場卡疊加 3 級示範標籤（可獨立開關；開啟時回報只入示範紀錄）。'
                              : 'Release 版停用示範標籤',
                          style: const TextStyle(color: V2.textMuted, fontSize: 12.5, height: 1.4),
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
                  leading: const Icon(Icons.verified_user_rounded, color: V2.textSecondary),
                  title: const Text('權限狀態', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  subtitle: Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text(_permissionStatus ?? '撳右邊重新檢查', style: const TextStyle(color: V2.textMuted, fontSize: 12.5)),
                  ),
                  trailing: IconButton(
                    key: const Key('settings_permissions_refresh'),
                    tooltip: '重新檢查',
                    icon: const Icon(Icons.refresh_rounded, color: V2.text),
                    onPressed: () => unawaited(_refresh()),
                  ),
                ),
                const Divider(indent: 16, endIndent: 16),
                ListTile(
                  key: const Key('settings_tutorial'),
                  contentPadding: const EdgeInsets.fromLTRB(16, 0, 12, 0),
                  leading: const Icon(Icons.school_rounded, color: V2.textSecondary),
                  title: const Text('新手教學與運作模式', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
                  trailing: const Icon(Icons.chevron_right_rounded, color: V2.textMuted),
                  onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const TutorialPage())),
                ),
              ],
            ),
          ),
          const V2GroupLabel('權限'),
          V2Panel(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              children: [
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
              title: const Text('原生狀態', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w600)),
              subtitle: Text(_nativeState.isEmpty ? '—' : _nativeState, style: const TextStyle(color: V2.textMuted, fontSize: 12.5)),
              children: [
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    _nativeDataJson.isEmpty ? '未有原生狀態資料' : _nativeDataJson,
                    style: const TextStyle(color: V2.textMuted, fontSize: 11.5, height: 1.4),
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
