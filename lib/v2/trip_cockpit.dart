import 'dart:async';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_config.dart';
import 'package:copilot/core/nav/nav_engine.dart';
import 'package:copilot/core/trip/diversion_models.dart';
import 'package:copilot/core/trip/trip_controller.dart';
import 'package:copilot/core/trip/trip_types.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'parking_deck.dart';
import 'theme.dart';
import 'widgets.dart';

/// 行程中「夜航」HUD：
/// - 全幅 3D 導航地圖 + 原生 SDK 轉向指示（頂）同 ETA（底）留返原位；
/// - 左上：狀態膠囊（目的地、空位燈、1 km 預備區），撳開行程詳情／改目的地；
/// - 右側：拇指位垂直圓掣（靜音、車場、P 搵位、路線總覽、結束）；
/// - 停車場牌堆浮喺 ETA 帶上面，一次一張。
class TripCockpit extends StatefulWidget {
  const TripCockpit({
    super.key,
    required this.controller,
    required this.navEngine,
    this.demoMode,
  });

  final TripController controller;
  final NavEngine navEngine;

  /// null＝讀 TripRuntime 實際模式；測試可指定。
  final bool? demoMode;

  @override
  State<TripCockpit> createState() => _TripCockpitState();
}

class _TripCockpitState extends State<TripCockpit> {
  /// 底部 ETA overlay bar 佔用嘅安全帶（右側圓掣同停車場牌堆都泊喺佢上面）。
  static const double footerBand = 76;

  bool _detailsOpen = false;
  final GlobalKey _deckKey = GlobalKey();
  double? _reportedBottom;
  StreamSubscription<TripSnapshot>? _snapshotSub;
  Timer? _pendingFixTimer;
  bool _pendingFixHintShown = false;
  bool _parkQueryInFlight = false;

  @override
  void initState() {
    super.initState();
    _watchPendingFix(widget.controller);
  }

  @override
  void didUpdateWidget(covariant TripCockpit oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.controller, widget.controller)) {
      _cancelPendingFixTimer(resetHint: true);
      _watchPendingFix(widget.controller);
    }
  }

  void _watchPendingFix(TripController controller) {
    _snapshotSub?.cancel();
    _snapshotSub = controller.changes.listen(_syncPendingFixTimer);
    _syncPendingFixTimer(controller.snapshot);
  }

  void _cancelPendingFixTimer({bool resetHint = false}) {
    _pendingFixTimer?.cancel();
    _pendingFixTimer = null;
    if (resetHint) _pendingFixHintShown = false;
  }

  void _syncPendingFixTimer(TripSnapshot data) {
    if (!data.onSitePendingFix) {
      _cancelPendingFixTimer(resetHint: true);
      return;
    }
    if (_pendingFixTimer != null || _pendingFixHintShown) return;
    _pendingFixTimer = Timer(AppConfig.onSitePendingFixHintDelay, () {
      _pendingFixTimer = null;
      if (!mounted || !widget.controller.snapshot.onSitePendingFix) return;
      _pendingFixHintShown = true;
      _showSnackBar('定位仲未夠準，建議手動輸入目的地');
    });
  }

  void _showSnackBar(String message, {SnackBarAction? action}) {
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message), action: action));
  }

  void _reportBottom(double deckHeight, bool deckOpen) {
    if (!mounted) return;
    // 牌堆開咗 → 避開牌堆＋ETA bar；牌堆收埋 → 避開底部膠囊＋ETA bar。
    final extra = deckOpen ? deckHeight : 48.0;
    final bottom = MediaQuery.paddingOf(context).bottom + footerBand + extra;
    if (_reportedBottom != null && (_reportedBottom! - bottom).abs() < 0.5) return;
    _reportedBottom = bottom;
    unawaited(widget.navEngine.setMapPadding(EdgeInsets.only(bottom: bottom)));
  }

  @override
  void dispose() {
    _snapshotSub?.cancel();
    _cancelPendingFixTimer();
    unawaited(widget.navEngine.setMapPadding(EdgeInsets.zero));
    super.dispose();
  }

  void _openDetails() {
    setState(() => _detailsOpen = true);
  }

  void _closeDetails() {
    if (_detailsOpen && mounted) setState(() => _detailsOpen = false);
  }

  /// P 掣（泊車）：有卡未開 → 開停車場牌堆；牌堆已開或未有卡 → 重新搵位（有結果自動開，無結果或錯誤顯示提示）。
  Future<void> _onPark(TripSnapshot data) async {
    if (!data.cardsOpen && data.cards.isNotEmpty) {
      widget.controller.toggleCards();
      return;
    }
    if (_parkQueryInFlight) return;
    final sessionBefore = widget.controller.sessionId;
    final epochBefore = widget.controller.destinationEpoch;
    _parkQueryInFlight = true;
    try {
      await widget.controller.requestRecommendation();
    } finally {
      _parkQueryInFlight = false;
    }
    if (!mounted) return;
    if (widget.controller.sessionId != sessionBefore || widget.controller.destinationEpoch != epochBefore) {
      return;
    }
    _handleRecommendOutcome(widget.controller.snapshot);
  }

  Future<void> _onExpandSearch() async {
    if (!mounted || _parkQueryInFlight) return;
    final sessionBefore = widget.controller.sessionId;
    final epochBefore = widget.controller.destinationEpoch;
    _parkQueryInFlight = true;
    try {
      await widget.controller.expandSearchRadius();
    } finally {
      _parkQueryInFlight = false;
    }
    if (!mounted) return;
    if (widget.controller.sessionId != sessionBefore || widget.controller.destinationEpoch != epochBefore) {
      return;
    }
    _handleRecommendOutcome(widget.controller.snapshot);
  }

  void _handleRecommendOutcome(TripSnapshot after) {
    switch (after.lastRecommendStatus) {
      case RecommendQueryStatus.serverIssue:
        _showSnackBar(after.serverIssue?.message ?? '伺服器暫時未能查詢停車場，請稍後再試');
      case RecommendQueryStatus.networkError:
        _showSnackBar('網絡唔順，暫時未能查詢停車場，請稍後再試');
      case RecommendQueryStatus.empty:
        if (after.needsExpansionPrompt) {
          _showSnackBar(
            '附近 1.5 km 暫無可用停車場，要唔要擴大搜尋範圍？',
            action: SnackBarAction(
              label: '擴大範圍',
              onPressed: () => unawaited(_onExpandSearch()),
            ),
          );
        } else {
          _showSnackBar('附近暫時搵唔到符合條件嘅停車場');
        }
      case RecommendQueryStatus.ok:
      case RecommendQueryStatus.none:
        break;
    }
  }

  @override
  Widget build(BuildContext context) {
    Theme.of(context); // 主題切換時成頁跟住 rebuild
    return StreamBuilder<TripSnapshot>(
      stream: widget.controller.changes,
      initialData: widget.controller.snapshot,
      builder: (context, snap) {
        final data = snap.data ?? widget.controller.snapshot;
        final pendingDiversion = data.pendingDiversion;
        final previousTrip = data.previousTripContext;
        final showDeck = data.cardsOpen && data.cards.isNotEmpty && pendingDiversion == null;
        final routeFailed = widget.controller.navTarget?.state == NavTargetState.failed;
        final hasWarning = routeFailed ||
            data.serverIssue != null ||
            data.voiceInputBlocked != null ||
            data.lockRelease != LockReleaseState.none;
        final pad = MediaQuery.paddingOf(context);
        WidgetsBinding.instance.addPostFrameCallback((_) {
          final box = _deckKey.currentContext?.findRenderObject() as RenderBox?;
          final deckHeight = showDeck && box != null && box.hasSize ? box.size.height : 0.0;
          _reportBottom(deckHeight, showDeck);
        });
        final destination = widget.controller.tsm.destinationName ?? data.destinationName;
        final navTarget = widget.controller.navTarget;
        final showEta = navTarget != null && navTarget.state != NavTargetState.failed;
        final demo = widget.demoMode ?? TripRuntime.instance.modeInfo.isDemo;
        final keyboard = MediaQuery.viewInsetsOf(context).bottom;
        return PopScope(
          canPop: !_detailsOpen,
          onPopInvokedWithResult: (didPop, _) {
            if (!didPop) _closeDetails();
          },
          child: Stack(
            children: [
              // 頂部全條留返俾 SDK 轉向指示／車道箭咀；我哋唔擺任何嘢上去（失敗橫額除外）。
              if (routeFailed)
                Positioned(
                  left: 12,
                  right: 78,
                  top: pad.top + 84,
                  child: _RouteFailedBanner(
                    message: routeFailedText(widget.controller.navTarget!.title, widget.navEngine.lastRouteStatus),
                  ),
                ),
            Positioned(
              right: 12,
              bottom: pad.bottom + footerBand,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  RailButton(
                    buttonKey: const Key('chrome_mute'),
                    tooltip: data.navMuted ? '轉彎聲' : '靜音',
                    caption: data.navMuted ? '開聲' : '靜音',
                    icon: data.navMuted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
                    onTap: () => unawaited(widget.controller.toggleNavMute()),
                  ),
                  const SizedBox(height: 8),
                  RailButton(
                    buttonKey: const Key('chrome_park'),
                    tooltip: '泊車：搵位／附近停車場',
                    caption: '泊車',
                    icon: Icons.local_parking_rounded,
                    emphasis: true,
                    badge: data.cards.length,
                    statusRing: resolveParkStatusRing(data).ring,
                    onTap: () => unawaited(_onPark(data)),
                  ),
                  const SizedBox(height: 8),
                  RailButton(
                    buttonKey: const Key('chrome_compass'),
                    tooltip: '路線總覽',
                    caption: '總覽',
                    icon: Icons.explore_rounded,
                    onTap: () => unawaited(widget.navEngine.showRouteOverview()),
                  ),
                  const SizedBox(height: 8),
                  RailButton(
                    buttonKey: const Key('chrome_exit'),
                    tooltip: '結束',
                    caption: '結束',
                    icon: Icons.close_rounded,
                    foreground: V2.notice,
                    onTap: () => unawaited(widget.controller.abortTripByUser()),
                  ),
                ],
              ),
            ),
            if (pendingDiversion != null)
              Positioned(
                left: 12,
                right: 78,
                bottom: pad.bottom + footerBand,
                child: _DiversionConfirmCard(
                  diversion: pendingDiversion,
                  onConfirm: () => unawaited(widget.controller.confirmPendingDiversion()),
                  onCancel: widget.controller.cancelPendingDiversion,
                ),
              ),
            if (showDeck)
              Positioned(
                left: 12,
                right: 78,
                bottom: pad.bottom + footerBand,
                child: ListenableBuilder(
                  listenable: Listenable.merge([
                    TripRuntime.instance.tagDemoEnabledNotifier,
                    TripRuntime.instance.activeDemoScenario,
                  ]),
                  builder: (context, _) => ParkingDeck(
                    key: _deckKey,
                    cards: data.cards,
                    pendingCarparkId: data.pendingSwitchCarparkId,
                    tagDemoEnabled: TripRuntime.instance.tagDemoEnabled,
                    demoScenario: TripRuntime.instance.effectiveDemoScenario,
                    primaryCardCount: data.primaryCardCount,
                    allTightBackupOnly: data.allTightBackupOnly,
                    activeIndex: data.activeCardIndex,
                    onConfirm: (index) => unawaited(widget.controller.confirmCandidate(index)),
                    onAcceptPending: () => unawaited(widget.controller.acceptPendingSwitch()),
                    onRejectPending: widget.controller.rejectPendingSwitch,
                    onDismiss: widget.controller.toggleCards,
                  ),
                ),
              ),
            // 細粒狀態膠囊（闊度跟內容，撳一下彈出行程詳情 overlay；DEMO 用細 tag 收喺入面）。
            // 泊喺 ETA bar 上面、左下角，唔會遮住 SDK 頂部轉向／車道箭咀；牌堆或繞路確認卡開咗就暫時收埋。
            if (!showDeck && pendingDiversion == null)
              Positioned(
                left: 12,
                right: 78,
                bottom: pad.bottom + (showEta ? 73 : 12),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (previousTrip != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: _RestorePreviousTripButton(
                          destinationName: previousTrip.destinationName,
                          onTap: () => unawaited(widget.controller.restorePreviousTrip()),
                        ),
                      ),
                    _StatusCapsule(
                      data: data,
                      destination: destination,
                      hasWarning: hasWarning,
                      demo: demo,
                      onTap: _openDetails,
                    ),
                  ],
                ),
              ),
            if (showEta)
              Positioned(
                left: 12,
                right: 12,
                bottom: pad.bottom + 10 + keyboard,
                child: _EtaBar(etaListenable: widget.navEngine.eta),
              ),
            if (_detailsOpen)
              Positioned.fill(
                child: _DetailsOverlay(
                  controller: widget.controller,
                  navEngine: widget.navEngine,
                  topInset: pad.top + 84 + 50,
                  bottomInset: pad.bottom + 12 + keyboard,
                  onClose: _closeDetails,
                ),
              ),
          ],
        ),
        );
      },
    );
  }
}

enum ParkRingKind {
  retryingAmber,
  offlineGreyBreathing,
  idleGrey,
  vacancyGreen,
  vacancyYellow,
  vacancyRed,
}

class ParkRingSpec {
  const ParkRingSpec({required this.kind, required this.ring});

  final ParkRingKind kind;
  final RailButtonRing ring;
}

/// 主泊車 `P` 掣狀態外框優先順序：
/// 1. 琥珀色呼吸框：`data.isRetrying == true`（自動重試或 429 等待中）。
/// 2. 灰色框：`greyBreathing` 慢呼吸；未就緒／未設目的地為低調灰幼框。
/// 3. 綠／黃／紅實心粗框：正常就緒且有有效新鮮空位評估時反映 `data.vacancyPip`。
ParkRingSpec resolveParkStatusRing(TripSnapshot data) {
  const ringKey = Key('park_status_ring');
  if (data.isRetrying) {
    return ParkRingSpec(
      kind: ParkRingKind.retryingAmber,
      ring: RailButtonRing(
        ringKey: ringKey,
        color: V2.notice,
        width: 3.0,
        breathing: true,
        breathDuration: const Duration(milliseconds: 950),
      ),
    );
  }
  if (data.state == TripState.greyBreathing || data.capsuleLight == CapsuleLight.greyBreathing) {
    return ParkRingSpec(
      kind: ParkRingKind.offlineGreyBreathing,
      ring: RailButtonRing(
        ringKey: ringKey,
        color: V2.textMuted,
        width: 2.5,
        breathing: true,
        breathDuration: const Duration(milliseconds: 2000),
      ),
    );
  }
  final hasDestination =
      (data.destinationName != null && data.destinationName!.trim().isNotEmpty) ||
      (data.destLat != null && data.destLng != null);
  final inactive =
      data.state == TripState.preFgs ||
      data.state == TripState.ended ||
      data.state == TripState.parkedConfirmed ||
      data.state == TripState.alertBreathing;
  if (inactive || !hasDestination || data.onSitePendingFix || !data.vacancyFresh || data.vacancyPip == StatusPip.none) {
    return ParkRingSpec(
      kind: ParkRingKind.idleGrey,
      ring: RailButtonRing(
        ringKey: ringKey,
        color: V2.textMuted.withValues(alpha: 0.7),
        width: 1.8,
        breathing: false,
      ),
    );
  }
  return switch (data.vacancyPip) {
    StatusPip.green => ParkRingSpec(
      kind: ParkRingKind.vacancyGreen,
      ring: RailButtonRing(ringKey: ringKey, color: V2.vacancyGo, width: 3.0, breathing: false),
    ),
    StatusPip.yellow => ParkRingSpec(
      kind: ParkRingKind.vacancyYellow,
      ring: RailButtonRing(ringKey: ringKey, color: V2.vacancyTight, width: 3.0, breathing: false),
    ),
    StatusPip.red => ParkRingSpec(
      kind: ParkRingKind.vacancyRed,
      ring: RailButtonRing(ringKey: ringKey, color: V2.vacancyLow, width: 3.0, breathing: false),
    ),
    StatusPip.none => ParkRingSpec(
      kind: ParkRingKind.idleGrey,
      ring: RailButtonRing(
        ringKey: ringKey,
        color: V2.textMuted.withValues(alpha: 0.7),
        width: 1.8,
        breathing: false,
      ),
    ),
  };
}

String routeFailedText(String title, String? status) {
  return '去「$title」嘅路線計算失敗${status == null ? '' : '（$status）'}。請檢查網絡／定位，再撳去或者確認一次。';
}

/// 診斷行：目的地 vs 實際導航目標＋最近確認結果（同 v1 文案一致）。
String v2NavTargetLine(TripController c) {
  final dest = c.tsm.destinationName;
  final t = c.navTarget;
  final String nav;
  if (t == null) {
    nav = '未開導航';
  } else {
    final kind = t.kind == NavTargetKind.carpark ? '停車場' : '目的地';
    nav = switch (t.state) {
      NavTargetState.starting => '計緊路線去$kind「${t.title}」',
      NavTargetState.guiding => '導航緊去$kind「${t.title}」',
      NavTargetState.failed => '去$kind「${t.title}」路線失敗',
    };
  }
  final note = c.confirmNote;
  return '目的地：${dest ?? '—'}｜$nav${note == null ? '' : '｜$note'}';
}

String vacancyLabel(TripSnapshot d) {
  if (!d.vacancyFresh) return d.cards.isEmpty ? '空位：未有數據' : '空位：資料未更新';
  return switch (d.vacancyPip) {
    StatusPip.green => '空位：充足',
    StatusPip.yellow => '空位：緊湊',
    StatusPip.red => '空位：緊張（有後備）',
    StatusPip.none => '空位：未知',
  };
}

class _VacancyLight extends StatelessWidget {
  const _VacancyLight({required this.data});

  final TripSnapshot data;

  @override
  Widget build(BuildContext context) {
    if (!data.vacancyFresh) {
      return Container(
        width: 14,
        height: 14,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          border: Border.all(color: V2.textMuted, width: 1.6),
        ),
      );
    }
    final color = switch (data.vacancyPip) {
      StatusPip.green => V2.vacancyGo,
      StatusPip.yellow => V2.vacancyTight,
      StatusPip.red => V2.vacancyLow,
      StatusPip.none => null,
    };
    if (color == null) {
      return Container(
        width: 14,
        height: 14,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          border: Border.all(color: V2.textMuted, width: 1.6),
        ),
      );
    }
    if (data.vacancyPip == StatusPip.red) {
      return BreathingDot(color: color, size: 12);
    }
    return Container(
      width: 12,
      height: 12,
      decoration: BoxDecoration(color: color, shape: BoxShape.circle),
    );
  }
}

class _StatusCapsule extends StatelessWidget {
  const _StatusCapsule({
    required this.data,
    required this.destination,
    required this.hasWarning,
    required this.demo,
    required this.onTap,
  });

  final TripSnapshot data;
  final String? destination;
  final bool hasWarning;
  final bool demo;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ready = data.readinessLatched ? '已入 1 km 預備區' : '未到 1 km 預備區';
    return Material(
      color: V2.panel,
      elevation: 4,
      shadowColor: Colors.black,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(22),
        side: BorderSide(color: V2.hairline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: const Key('trip_status_capsule'),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(10, 6, 6, 6),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              SizedBox(width: 12, child: Center(child: _VacancyLight(data: data))),
              const SizedBox(width: 8),
              Flexible(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Flexible(
                          child: Text(
                            destination ?? (data.onSitePendingFix ? '現場即泊' : '未設終點'),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(color: V2.text, fontSize: 13.5, fontWeight: FontWeight.w800, height: 1.2),
                          ),
                        ),
                        if (demo)
                          Padding(
                            padding: const EdgeInsets.only(left: 6),
                            child: Container(
                              key: const Key('trip_demo_badge'),
                              padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                              decoration: BoxDecoration(
                                color: V2.signal,
                                borderRadius: BorderRadius.circular(5),
                              ),
                              child: Text(
                                'DEMO',
                                style: TextStyle(color: V2.onSignal, fontSize: 9, fontWeight: FontWeight.w800, letterSpacing: 0.3, height: 1.25),
                              ),
                            ),
                          ),
                      ],
                    ),
                    const SizedBox(height: 1),
                    Text(
                      data.onSitePendingFix ? '等緊精確定位…' : '${vacancyLabel(data)} · $ready',
                      key: const Key('trip_status_line'),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(color: V2.textSecondary, fontSize: 11, fontWeight: FontWeight.w600, height: 1.2),
                    ),
                  ],
                ),
              ),
              if (hasWarning)
                Padding(
                  padding: EdgeInsets.only(left: 5),
                  child: Icon(Icons.error_outline_rounded, size: 15, color: V2.notice),
                ),
              Padding(
                padding: EdgeInsets.only(left: 3),
                child: Icon(Icons.expand_more_rounded, size: 17, color: V2.textMuted),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _RestorePreviousTripButton extends StatelessWidget {
  const _RestorePreviousTripButton({
    required this.destinationName,
    required this.onTap,
  });

  final String destinationName;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: V2.panelRaised,
      elevation: 4,
      shadowColor: Colors.black,
      shape: StadiumBorder(side: BorderSide(color: V2.signal, width: 1.2)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: const Key('restore_previous_trip_button'),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.undo_rounded, size: 16, color: V2.signal),
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  '返去原目的地（$destinationName）',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: V2.text, fontSize: 12.5, fontWeight: FontWeight.w800),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _DiversionConfirmCard extends StatelessWidget {
  const _DiversionConfirmCard({
    required this.diversion,
    required this.onConfirm,
    required this.onCancel,
  });

  final PendingDiversion diversion;
  final VoidCallback onConfirm;
  final VoidCallback onCancel;

  @override
  Widget build(BuildContext context) {
    final categoryLabel = diversion.category?.displayNameTc ?? '繞路';
    final hint = diversion.candidate?.metadataHint;
    return Material(
      key: const Key('diversion_confirm_card'),
      color: V2.panel,
      elevation: 8,
      shadowColor: Colors.black,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(V2.rPanel),
        side: BorderSide(color: V2.signal.withValues(alpha: 0.7), width: 1.2),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                V2Pill(
                  label: categoryLabel,
                  foreground: V2.onSignal,
                  background: V2.signal,
                  borderColor: Colors.transparent,
                ),
                const SizedBox(width: 8),
                Text(
                  diversion.formattedDistance,
                  style: TextStyle(color: V2.textSecondary, fontSize: 13, fontWeight: FontWeight.w700),
                ),
                const Spacer(),
                Text(
                  '${diversion.effectiveTtlSeconds}秒後取消',
                  style: TextStyle(color: V2.textMuted, fontSize: 11.5, fontWeight: FontWeight.w600),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              diversion.targetName,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: V2.text, fontSize: 17, fontWeight: FontWeight.w800),
            ),
            if (hint != null && hint.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                hint,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: V2.notice, fontSize: 12.5, fontWeight: FontWeight.w600),
              ),
            ],
            const SizedBox(height: 6),
            Text(
              diversion.spokenCue,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: V2.textSecondary, fontSize: 12.5, height: 1.35),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: FilledButton(
                    key: const Key('diversion_confirm_accept'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(0, 44),
                      shape: const StadiumBorder(),
                      textStyle: const TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800),
                    ),
                    onPressed: onConfirm,
                    child: const Text('確認轉去'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton(
                    key: const Key('diversion_confirm_cancel'),
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 44),
                      shape: const StadiumBorder(),
                      textStyle: const TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800),
                    ),
                    onPressed: onCancel,
                    child: const Text('取消'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _RouteFailedBanner extends StatelessWidget {
  const _RouteFailedBanner({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return Material(
      key: const Key('route_failed_banner'),
      color: V2.noticePanel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(V2.rCard),
        side: BorderSide(color: V2.notice, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.warning_amber_rounded, color: V2.notice, size: 19),
            const SizedBox(width: 9),
            Expanded(
              child: Text(
                message,
                style: TextStyle(color: V2.notice, fontSize: 13, fontWeight: FontWeight.w600, height: 1.4),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// 行程詳情 pop-up overlay：浮喺地圖上面嘅卡（唔用 bottom sheet，唔會被 system bar／鍵盤遮住）。
/// 有透明 scrim，撳出面或者 X 收埋；撳「去」提交改目的地後自動收埋。live 跟 controller.changes 更新。
class _DetailsOverlay extends StatelessWidget {
  const _DetailsOverlay({
    required this.controller,
    required this.navEngine,
    required this.topInset,
    required this.bottomInset,
    required this.onClose,
  });

  final TripController controller;
  final NavEngine navEngine;
  final double topInset;
  final double bottomInset;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    return TweenAnimationBuilder<double>(
      tween: Tween<double>(begin: 0, end: 1),
      duration: const Duration(milliseconds: 200),
      curve: Curves.easeOutCubic,
      builder: (context, t, child) => Opacity(
        opacity: t,
        child: Transform.translate(offset: Offset(0, -10 * (1 - t)), child: child),
      ),
      child: Stack(
        children: [
          Positioned.fill(
            child: GestureDetector(
              key: const Key('trip_details_scrim'),
              behavior: HitTestBehavior.opaque,
              onTap: onClose,
              child: const ColoredBox(color: Color(0x99000000)),
            ),
          ),
          Positioned(
            left: 12,
            right: 12,
            top: topInset,
            bottom: bottomInset,
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () {},
              child: _TripDetailsCard(controller: controller, navEngine: navEngine, onClose: onClose),
            ),
          ),
        ],
      ),
    );
  }
}

class _TripDetailsCard extends StatefulWidget {
  const _TripDetailsCard({required this.controller, required this.navEngine, required this.onClose});

  final TripController controller;
  final NavEngine navEngine;
  final VoidCallback onClose;

  @override
  State<_TripDetailsCard> createState() => _TripDetailsCardState();
}

class _TripDetailsCardState extends State<_TripDetailsCard> {
  final TextEditingController _destination = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _destination.dispose();
    super.dispose();
  }

  Future<void> _submitDestination() async {
    if (_busy) return;
    final raw = _destination.text;
    setState(() => _busy = true);
    try {
      widget.onClose();
      await widget.controller.submitDestinationText(raw);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return StreamBuilder<TripSnapshot>(
      stream: widget.controller.changes,
      initialData: widget.controller.snapshot,
      builder: (context, snap) {
        final data = snap.data ?? widget.controller.snapshot;
        final origin = data.lastOriginLat == null
            ? null
            : '${data.lastOriginLat!.toStringAsFixed(5)}, ${data.lastOriginLng!.toStringAsFixed(5)}';
        final navTarget = widget.controller.navTarget;
        final routeFailed = navTarget?.state == NavTargetState.failed;
        final extra = _TripExtraLines(data);
        return Material(
          key: const Key('trip_details_overlay'),
          color: V2.panel,
          elevation: 12,
          shadowColor: Colors.black,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(V2.rPanel),
            side: BorderSide(color: V2.hairline, width: 1),
          ),
          clipBehavior: Clip.antiAlias,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 12, 6, 6),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        data.destinationName ?? widget.controller.tsm.destinationName ?? '行程',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(color: V2.text, fontSize: 19, fontWeight: FontWeight.w800),
                      ),
                    ),
                    IconButton(
                      key: const Key('trip_details_close'),
                      tooltip: '收埋',
                      icon: Icon(Icons.close_rounded, color: V2.textSecondary),
                      onPressed: widget.onClose,
                    ),
                  ],
                ),
              ),
              Flexible(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      V2Panel(
                        raised: true,
                        radius: V2.rCard,
                        padding: const EdgeInsets.all(14),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (origin != null) _DetailRow(icon: Icons.trip_origin_rounded, text: '起點 $origin'),
                            if (data.destinationName != null)
                              _DetailRow(icon: Icons.place_rounded, text: '終點 ${data.destinationName}'),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 8,
                              runSpacing: 8,
                              children: [
                                if (data.onSitePendingFix) const V2Pill(label: '等緊精確定位…'),
                                V2Pill(label: data.readinessLatched ? '已入 1 km 預備區' : '未到 1 km 預備區'),
                                V2Pill(
                                  label: vacancyLabel(data),
                                  foreground: V2.text,
                                  leading: SizedBox(width: 14, child: Center(child: _VacancyLight(data: data))),
                                ),
                                for (final line in extra.warnings)
                                  V2Pill(label: line, foreground: V2.notice, background: V2.noticePanel, borderColor: V2.notice),
                              ],
                            ),
                            const SizedBox(height: 10),
                            Text(
                              v2NavTargetLine(widget.controller),
                              key: const Key('nav_target_line'),
                              style: TextStyle(color: V2.textSecondary, fontSize: 12.5, height: 1.4),
                            ),
                            if (routeFailed) ...[
                              const SizedBox(height: 8),
                              _RouteFailedBanner(message: routeFailedText(navTarget!.title, widget.navEngine.lastRouteStatus)),
                            ],
                          ],
                        ),
                      ),
                      const SizedBox(height: 14),
                      Text('改目的地', style: TextStyle(color: V2.text, fontSize: 15, fontWeight: FontWeight.w700)),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          Expanded(
                            child: TextField(
                              key: const Key('details_destination_field'),
                              controller: _destination,
                              style: TextStyle(color: V2.text, fontSize: 16),
                              cursorColor: V2.signal,
                              textInputAction: TextInputAction.done,
                              onSubmitted: (_) => _submitDestination(),
                              decoration: InputDecoration(
                                hintText: '終點',
                                prefixIcon: Icon(Icons.search_rounded, color: V2.textSecondary),
                              ),
                            ),
                          ),
                          const SizedBox(width: 10),
                          FilledButton(
                            key: const Key('details_destination_submit'),
                            style: FilledButton.styleFrom(
                              minimumSize: const Size(64, 52),
                              padding: const EdgeInsets.symmetric(horizontal: 22),
                            ),
                            onPressed: _busy ? null : _submitDestination,
                            child: const Text('去'),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// 狀態行額外提示（舊車位釋放／語音停用／伺服器問題）。
class _TripExtraLines {
  _TripExtraLines(TripSnapshot data)
      : warnings = [
          ...switch (data.lockRelease) {
            LockReleaseState.none => const <String>[],
            LockReleaseState.pending => ['舊車位釋放中'],
            LockReleaseState.failed => ['舊車位未釋放（會重試）'],
            LockReleaseState.unsupported => ['舊車位：伺服器唔支援即時釋放'],
          },
          if (data.voiceInputBlocked != null) '語音停用（${data.voiceInputBlocked}），用手動掣',
          if (data.serverIssue != null) data.serverIssue!.message,
        ];

  final List<String> warnings;
}

class _DetailRow extends StatelessWidget {
  const _DetailRow({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(
        children: [
          Icon(icon, size: 16, color: V2.textMuted),
          const SizedBox(width: 9),
          Expanded(
            child: Text(text, style: TextStyle(color: V2.text, fontSize: 14.5, fontWeight: FontWeight.w600)),
          ),
        ],
      ),
    );
  }
}

String formatEtaClock(DateTime arrival) {
  final h = arrival.hour.toString().padLeft(2, '0');
  final m = arrival.minute.toString().padLeft(2, '0');
  return '$h:$m';
}

String formatEtaDuration(int seconds) {
  final totalMinutes = seconds <= 0 ? 0 : (seconds / 60).ceil();
  final h = totalMinutes ~/ 60;
  final m = totalMinutes % 60;
  if (h > 0) return m == 0 ? '$h 小時' : '$h 小時 $m 分鐘';
  return '$totalMinutes 分鐘';
}

String formatEtaDistance(int meters) {
  final safe = meters < 0 ? 0 : meters;
  if (safe >= 1000) return '${(safe / 1000).toStringAsFixed(1)} 公里';
  return '$safe 米';
}

/// 底部 ETA overlay：預計到達 HH:mm（SDK 剩餘時間即時推算）＋剩餘分鐘＋距離。
/// 取代 SDK 原生 footer（已關），唔會被系統 navigation bar 遮住。
class _EtaBar extends StatelessWidget {
  const _EtaBar({this.etaListenable});

  final ValueListenable<NavEta?>? etaListenable;

  @override
  Widget build(BuildContext context) {
    final listenable = etaListenable;
    return Material(
      key: const Key('trip_eta_bar'),
      color: V2.panel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(24),
        side: BorderSide(color: V2.hairline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        child: listenable == null
            ? const _EtaBarContent(eta: null)
            : ValueListenableBuilder<NavEta?>(
                valueListenable: listenable,
                builder: (context, eta, _) => _EtaBarContent(eta: eta),
              ),
      ),
    );
  }
}

class _EtaBarContent extends StatelessWidget {
  const _EtaBarContent({this.eta});

  final NavEta? eta;

  @override
  Widget build(BuildContext context) {
    final eta = this.eta;
    final clock = eta == null ? '--:--' : formatEtaClock(DateTime.now().add(Duration(seconds: eta.remainingSeconds)));
    return Row(
      children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
          decoration: BoxDecoration(
            color: const Color(0xFF2E2408),
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: const Color(0x80FFC53D), width: 1),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.schedule_rounded, size: 16, color: V2.signal),
              const SizedBox(width: 6),
              Text(
                '預計到達 $clock',
                key: const Key('trip_eta_clock'),
                style: TextStyle(
                  color: V2.signal,
                  fontSize: 14.5,
                  fontWeight: FontWeight.w800,
                  fontFeatures: [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Align(
            alignment: Alignment.centerRight,
            child: eta == null
                ? Text(
                    '計算行程時間中…',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: V2.textMuted, fontSize: 13.5, fontWeight: FontWeight.w600),
                  )
                : FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: Alignment.centerRight,
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          formatEtaDuration(eta.remainingSeconds),
                          key: const Key('trip_eta_time'),
                          style: TextStyle(
                            color: V2.text,
                            fontSize: 16,
                            fontWeight: FontWeight.w800,
                            fontFeatures: [FontFeature.tabularFigures()],
                          ),
                        ),
                        Padding(
                          padding: EdgeInsets.symmetric(horizontal: 8),
                          child: Text('·', style: TextStyle(color: V2.textMuted, fontSize: 15, fontWeight: FontWeight.w700)),
                        ),
                        Text(
                          formatEtaDistance(eta.remainingMeters),
                          key: const Key('trip_eta_distance'),
                          style: TextStyle(
                            color: V2.textSecondary,
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                            fontFeatures: [FontFeature.tabularFigures()],
                          ),
                        ),
                      ],
                    ),
                  ),
          ),
        ),
      ],
    );
  }
}
