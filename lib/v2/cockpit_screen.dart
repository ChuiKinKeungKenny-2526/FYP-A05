import 'dart:async';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/nav/nav_engine.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/platform/trip_permissions.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:copilot/core/voice/hotword_ui_state.dart';
import 'package:copilot/core/voice/voice_capability.dart';
import 'package:copilot/features/nav_shell/home_map_backdrop.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'preferences_page.dart';
import 'settings_page.dart';
import 'theme.dart';
import 'theme_controller.dart';
import 'trip_cockpit.dart';
import 'trips_page.dart';
import 'tutorial_page.dart';
import 'widgets.dart';

/// 泊得住 2.0 主殼：地圖永遠係首頁。
/// Pre-trip：頂部模式標籤＋座艙選單，底部 dock（搜尋＋出發／現場即泊）。
/// 行程中：全幅導航交俾 [TripCockpit]。
class CockpitScreen extends StatefulWidget {
  const CockpitScreen({super.key});

  @override
  State<CockpitScreen> createState() => _CockpitScreenState();
}

class _CockpitScreenState extends State<CockpitScreen> with WidgetsBindingObserver {
  final TripPermissionPort _permPort = TripPermissionPort();
  String? _permissionBanner;
  StartGateResult? _blocked;
  bool _starting = false;
  TripController? _watched;
  StreamSubscription<TripSnapshot>? _tripChanges;
  bool _lastMapDark = true;

  NavEngine? get _navEngine => TripRuntime.instance.navEngine ?? TripRuntime.instance.controller?.navEngine;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    OverlayChannel.attach();
    TripRuntime.instance.generation.addListener(_onRuntimeRebuilt);
    V2ThemeController.instance.addListener(_onThemeChanged);
    unawaited(_ensureRuntime());
  }

  @override
  void dispose() {
    V2ThemeController.instance.removeListener(_onThemeChanged);
    WidgetsBinding.instance.removeObserver(this);
    _tripChanges?.cancel();
    TripRuntime.instance.generation.removeListener(_onRuntimeRebuilt);
    super.dispose();
  }

  void _onThemeChanged() {
    if (mounted) setState(() {});
    _syncMapBrightness();
  }

  /// 地圖／SDK 導航指示跟 app 主題轉深／淺色。
  void _syncMapBrightness() {
    final dark = V2.isDark;
    if (dark == _lastMapDark) return;
    _lastMapDark = dark;
    final engine = _navEngine;
    if (engine != null) unawaited(engine.setMapBrightness(dark: dark));
  }

  Future<void> _ensureRuntime() async {
    try {
      await TripRuntime.instance.attach();
      final engine = _navEngine;
      if (engine != null) {
        unawaited(engine.ensureInitialized());
        unawaited(engine.setMapBrightness(dark: V2.isDark));
        _lastMapDark = V2.isDark;
      }
    } catch (_) {}
    _watchTrip();
    if (mounted) setState(() {});
  }

  void _watchTrip() {
    final controller = TripRuntime.instance.controller;
    if (identical(controller, _watched)) return;
    _tripChanges?.cancel();
    _watched = controller;
    if (controller == null) return;
    _tripChanges = controller.changes.listen((_) {
      if (mounted) setState(() {});
    });
  }

  void _onRuntimeRebuilt() {
    _watchTrip();
    if (mounted) setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_onResumed());
  }

  /// 返回 App 重新檢查：行程中精確位置被收回 → 安全結束（停 FGS、導航、釋放鎖位）。
  Future<void> _onResumed() async {
    final snap = await _permPort.states();
    if (!mounted) return;
    if (!snap.nativeAvailable || snap[TripPermissionKind.location].granted) {
      unawaited(_navEngine?.onLocationPermissionGranted());
    }
    final controller = TripRuntime.instance.controller;
    if (controller == null || !controller.tripRunning) return;
    if (snap.nativeAvailable && !snap[TripPermissionKind.location].granted) {
      await controller.abortTripByUser(allowParkedCandidate: false);
      if (!mounted) return;
      setState(() {
        _blocked = StartGateResult.locationDenied;
        _permissionBanner = '精確位置權限已被收回，行程已安全結束。';
      });
      return;
    }
    controller.updateVoiceCapability(await _voiceCapability());
  }

  Future<CapabilitySnapshot> _voiceCapability() async => deriveVoiceCapability(
        await _permPort.voiceFacts(),
        userVoiceEnabled: TripRuntime.instance.preferences.hotwordEnabled,
      );

  Future<void> _syncVoiceCapability() async {
    final controller = TripRuntime.instance.controller;
    if (controller == null || !controller.tripRunning) return;
    final voice = await _voiceCapability();
    if (!mounted) return;
    controller.updateVoiceCapability(voice);
  }

  Future<bool> _explainLocation() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        key: const Key('location_explain_dialog'),
        icon: Icon(Icons.location_on_rounded, color: V2.signal, size: 30),
        title: const Text('需要精確位置'),
        content: const Text('泊車副駕要用精確位置計你同目的地嘅距離，喺大約 1 km 前推介停車場。只會喺行程期間（App 開住或前景服務通知顯示時）使用，唔會背景追蹤。'),
        actionsPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
        actions: [
          TextButton(
            key: const Key('location_explain_cancel'),
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('唔係而家'),
          ),
          FilledButton(
            key: const Key('location_explain_continue'),
            style: FilledButton.styleFrom(minimumSize: const Size(0, 46), padding: const EdgeInsets.symmetric(horizontal: 26)),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('繼續'),
          ),
        ],
      ),
    );
    return ok == true;
  }

  static String _blockedText(StartGateResult r) => switch (r) {
        StartGateResult.locationNeedsSettings =>
          '未開到行程：需要「精確位置」。Android 唔會再彈對話框，請去系統設定 → 權限 → 位置，揀「使用 App 時允許」同開「使用精確位置」。',
        StartGateResult.locationServicesOff => '未開到行程：手機定位（GPS）未開。請喺快速設定開定位再試。',
        _ => '未開到行程：需要「精確位置」先可以喺目的地附近推介停車場。通知、藍牙、咪都係可選，唔使開都得。',
      };

  Future<void> _startFromGesture({bool onSite = false}) async {
    if (_starting) return;
    _starting = true;
    try {
      await TripRuntime.instance.attach();
      _watchTrip();
      final gate = await StartPermissionFlow(_permPort).ensureForStart(explainLocation: _explainLocation);
      if (!mounted) return;
      if (gate != StartGateResult.allowed) {
        setState(() {
          _blocked = gate;
          _permissionBanner = _blockedText(gate);
        });
        return;
      }
      setState(() => _blocked = null);
      unawaited(_navEngine?.onLocationPermissionGranted());
      await TripRuntime.instance.platform!.checkStartGate();
      final controller = TripRuntime.instance.controller!;
      final voice = await _voiceCapability();
      // 現場即泊：StartupEntry.onSite；FGS 起咗之後第一個精度 ≤100 m 嘅 fix 鎖做目的地並即時 recommend。
      final outcome = onSite ? await controller.startOnSite(voice: voice) : await controller.start(StartupEntry.a2, voice: voice);
      if (!mounted) return;
      setState(() => _permissionBanner = outcome.accepted ? null : '未能開始行程');
    } on MissingPluginException {
      return;
    } on PlatformException catch (error) {
      if (!mounted) return;
      await _showPermissionGap(error);
    } finally {
      _starting = false;
    }
  }

  Future<void> _showPermissionGap(PlatformException error) async {
    Object? status;
    try {
      status = await OverlayChannel.getPermissionStatus();
    } on PlatformException catch (statusError) {
      status = statusError.message;
    } on MissingPluginException {
      status = null;
    }
    if (!mounted) return;
    final missing = error.details is Map ? (error.details as Map)['missingItems'] : null;
    final banner = missing == null
        ? '請查看主畫面頂部權限狀態橫額。請泊好車後再處理。'
        : '權限未齊：$missing。請查看主畫面頂部權限狀態橫額。請泊好車後再處理。';
    setState(() => _permissionBanner = status == null ? banner : '$banner $status');
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('請查看主畫面頂部權限狀態橫額。請泊好車後再處理。')));
  }

  void _openGarage() {
    showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      isScrollControlled: true,
      builder: (sheetCtx) {
        void go(Widget page) {
          Navigator.of(sheetCtx).pop();
          Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => page)).then((_) {
            if (mounted) unawaited(_syncVoiceCapability());
          });
        }

        return _GarageSheet(
          onTrips: () => go(const TripsPage()),
          onPreferences: () => go(const PreferencesPage()),
          onSettings: () => go(const SettingsPage()),
          onTutorial: () => go(const TutorialPage()),
        );
      },
    );
  }

  Widget _homeLayer(BuildContext context) {
    final info = TripRuntime.instance.modeInfo;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: ModeBadge(key: const Key('map_mode_marker'), marker: info.marker, demo: info.isDemo),
                  ),
                ),
                const SizedBox(width: 10),
                _HomeMenuButton(onTap: _openGarage),
              ],
            ),
            if (_permissionBanner != null)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: _PermissionNotice(
                  message: _permissionBanner!,
                  canRetry: _blocked != null && _blocked != StartGateResult.locationNeedsSettings,
                  onRetry: () => unawaited(_startFromGesture()),
                  onOpenSettings: () => unawaited(_permPort.openAppSettings()),
                ),
              ),
            const Spacer(),
            _HomeDock(
              onSubmit: (raw) => TripRuntime.instance.controller!.submitDestinationText(raw),
              onDepart: () => unawaited(_startFromGesture()),
              onHere: () => unawaited(_startFromGesture(onSite: true)),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    Theme.of(context); // 主題切換時成頁跟住 rebuild
    if (V2.isDark != _lastMapDark) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _syncMapBrightness());
    }
    final controller = TripRuntime.instance.controller;
    final inTrip = controller != null && controller.snapshot.sessionId != null;
    final engine = _navEngine ?? controller?.navEngine;
    return Scaffold(
      backgroundColor: V2.canvas,
      body: Stack(
        children: [
          Positioned.fill(
            child: HomeMapBackdrop(key: const Key('stable_nav_view'), navEngine: engine),
          ),
          if (inTrip)
            Positioned.fill(
              child: TripCockpit(
                controller: controller,
                navEngine: engine ?? controller.navEngine,
                demoMode: TripRuntime.instance.modeInfo.isDemo,
              ),
            )
          else
            Positioned.fill(child: _homeLayer(context)),
        ],
      ),
    );
  }
}

class _HomeMenuButton extends StatelessWidget {
  const _HomeMenuButton({required this.onTap});

  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: V2.panel,
      elevation: 4,
      shadowColor: Colors.black,
      shape: CircleBorder(side: BorderSide(color: V2.hairline, width: 1)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: const Key('home_menu'),
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: SizedBox(width: 48, height: 48, child: Icon(Icons.apps_rounded, color: V2.text, size: 24)),
      ),
    );
  }
}

class _PermissionNotice extends StatelessWidget {
  const _PermissionNotice({
    required this.message,
    required this.canRetry,
    required this.onRetry,
    required this.onOpenSettings,
  });

  final String message;
  final bool canRetry;
  final VoidCallback onRetry;
  final VoidCallback onOpenSettings;

  @override
  Widget build(BuildContext context) {
    return V2Panel(
      key: const Key('permission_banner'),
      raised: true,
      radius: V2.rCard,
      padding: const EdgeInsets.fromLTRB(14, 14, 10, 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(padding: EdgeInsets.only(top: 1), child: Icon(Icons.warning_amber_rounded, color: V2.signal, size: 20)),
              const SizedBox(width: 10),
              Expanded(child: Text(message, style: TextStyle(color: V2.text, fontSize: 14.5, height: 1.45))),
            ],
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              if (canRetry) TextButton(key: const Key('permission_retry'), onPressed: onRetry, child: const Text('再試')),
              TextButton(key: const Key('permission_open_settings'), onPressed: onOpenSettings, child: const Text('去系統設定')),
            ],
          ),
        ],
      ),
    );
  }
}

/// 底部 dock：搜尋 pill（終點 → 去）＋ 出發（signal）＋ 現場即泊（outline）。
class _HomeDock extends StatefulWidget {
  const _HomeDock({required this.onSubmit, required this.onDepart, required this.onHere});

  final Future<void> Function(String raw) onSubmit;
  final VoidCallback onDepart;
  final VoidCallback onHere;

  @override
  State<_HomeDock> createState() => _HomeDockState();
}

class _HomeDockState extends State<_HomeDock> {
  final TextEditingController _text = TextEditingController();
  final FocusNode _focusNode = FocusNode();
  int _lastDestinationSeq = 0;
  bool _wasCommandListening = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _lastDestinationSeq = HotwordUiState.instance.destinationSeq;
    HotwordUiState.instance.addListener(_onHotwordChanged);
  }

  @override
  void dispose() {
    HotwordUiState.instance.removeListener(_onHotwordChanged);
    _focusNode.dispose();
    _text.dispose();
    super.dispose();
  }

  void _onHotwordChanged() {
    final state = HotwordUiState.instance;
    if (state.destinationSeq != _lastDestinationSeq && (state.destinationText?.isNotEmpty ?? false)) {
      _lastDestinationSeq = state.destinationSeq;
      _text.text = state.destinationText!;
      _text.selection = TextSelection.collapsed(offset: _text.text.length);
      _focusNode.requestFocus();
    }
    final commandListening = state.isCommandListening;
    if (commandListening && !_wasCommandListening) {
      _focusNode.requestFocus();
    }
    _wasCommandListening = commandListening;
    if (mounted) setState(() {});
  }

  Future<void> _submit() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await widget.onSubmit(_text.text);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return V2Panel(
      padding: const EdgeInsets.all(12),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (HotwordUiState.instance.isCommandListening)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(
                key: const Key('hotword_hint'),
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Icon(Icons.mic_rounded, color: V2.signal, size: 16),
                  const SizedBox(width: 6),
                  Text(
                    '聽緊…去邊度？',
                    style: TextStyle(color: V2.signal, fontSize: 13, fontWeight: FontWeight.w700),
                  ),
                ],
              ),
            ),
          Container(
            height: 56,
            decoration: BoxDecoration(
              color: V2.panelRaised,
              borderRadius: BorderRadius.circular(999),
              border: Border.all(color: V2.hairlineSoft, width: 1),
            ),
            child: Row(
              children: [
                const SizedBox(width: 16),
                Icon(Icons.search_rounded, color: V2.textSecondary, size: 24),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    key: const Key('destination_field'),
                    controller: _text,
                    focusNode: _focusNode,
                    style: TextStyle(color: V2.text, fontSize: 17),
                    cursorColor: V2.signal,
                    textInputAction: TextInputAction.done,
                    onSubmitted: (_) => _submit(),
                    decoration: InputDecoration(
                      hintText: '去邊度？',
                      hintStyle: TextStyle(color: V2.textMuted, fontSize: 17),
                      filled: false,
                      isDense: true,
                      contentPadding: EdgeInsets.zero,
                      border: InputBorder.none,
                      enabledBorder: InputBorder.none,
                      focusedBorder: InputBorder.none,
                      disabledBorder: InputBorder.none,
                    ),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.only(left: 6, right: 6),
                  child: FilledButton(
                    key: const Key('destination_submit'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(64, 44),
                      padding: const EdgeInsets.symmetric(horizontal: 20),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
                    ),
                    onPressed: _busy ? null : _submit,
                    child: const Text('去'),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                flex: 3,
                child: FilledButton(
                  key: const Key('map_depart'),
                  style: FilledButton.styleFrom(
                    minimumSize: const Size.fromHeight(56),
                    shape: const StadiumBorder(),
                    textStyle: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800),
                  ),
                  onPressed: widget.onDepart,
                  child: const Text('出發'),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                flex: 2,
                child: OutlinedButton(
                  key: const Key('map_on_site'),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size.fromHeight(56),
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    shape: const StadiumBorder(),
                    foregroundColor: V2.text,
                    side: BorderSide(color: V2.hairline, width: 1.2),
                    textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                  ),
                  onPressed: widget.onHere,
                  child: const Text('現場即泊'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _GarageSheet extends StatelessWidget {
  const _GarageSheet({
    required this.onTrips,
    required this.onPreferences,
    required this.onSettings,
    required this.onTutorial,
  });

  final VoidCallback onTrips;
  final VoidCallback onPreferences;
  final VoidCallback onSettings;
  final VoidCallback onTutorial;

  @override
  Widget build(BuildContext context) {
    final info = TripRuntime.instance.modeInfo;
    return SafeArea(
      top: false,
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(12, 0, 12, 14),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 2, 8, 8),
              child: Align(alignment: Alignment.centerLeft, child: ModeBadge(marker: info.marker, demo: info.isDemo)),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 0, 8, 10),
              child: Text(
                '今日行程、偏好、設定同教學都喺呢度。',
                style: TextStyle(color: V2.textMuted, fontSize: 13),
              ),
            ),
            _GarageTile(
              tileKey: const Key('home_open_trips'),
              icon: Icons.receipt_long_rounded,
              title: '今日行程',
              subtitle: '泊妥確認、行程反饋',
              onTap: onTrips,
            ),
            _GarageTile(
              tileKey: const Key('home_open_preferences'),
              icon: Icons.tune_rounded,
              title: '偏好',
              subtitle: '泊車口味、語音熱詞',
              onTap: onPreferences,
            ),
            _GarageTile(
              tileKey: const Key('home_open_settings'),
              icon: Icons.settings_rounded,
              title: '設定',
              subtitle: '權限、DEMO 模式、診斷',
              onTap: onSettings,
            ),
            _GarageTile(
              tileKey: const Key('home_open_tutorial'),
              icon: Icons.school_rounded,
              title: '新手教學',
              subtitle: '4 步學識點用',
              onTap: onTutorial,
            ),
          ],
        ),
      ),
    );
  }
}

class _GarageTile extends StatelessWidget {
  const _GarageTile({
    required this.tileKey,
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  final Key tileKey;
  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      key: tileKey,
      borderRadius: BorderRadius.circular(20),
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 10),
        child: Row(
          children: [
            Container(
              width: 46,
              height: 46,
              decoration: BoxDecoration(color: V2.panelRaised, shape: BoxShape.circle),
              child: Icon(icon, color: V2.text, size: 22),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: TextStyle(color: V2.text, fontSize: 16.5, fontWeight: FontWeight.w700)),
                  const SizedBox(height: 1),
                  Text(subtitle, style: TextStyle(color: V2.textMuted, fontSize: 12.5)),
                ],
              ),
            ),
            Icon(Icons.chevron_right_rounded, color: V2.textMuted),
          ],
        ),
      ),
    );
  }
}
