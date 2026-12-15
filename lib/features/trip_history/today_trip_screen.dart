import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_colors.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:copilot/features/trip_history/quick_feedback_bar.dart';
import 'package:flutter/material.dart';

class TodayTripView {
  TodayTripView({
    required this.sessionId,
    required this.carparkId,
    required this.carparkName,
    required this.parkedAtEpochMs,
    required this.status,
    required this.confirmSyncPending,
    required this.feedbackSubmitted,
    required this.confirmSyncSent,
    this.syncRejected,
  });

  final String sessionId;
  final String carparkId;
  final String carparkName;
  final int parkedAtEpochMs;
  final String status;
  final bool confirmSyncPending;
  final bool feedbackSubmitted;
  final bool confirmSyncSent;
  final String? syncRejected;

  String? get confirmBlockText {
    if (syncRejected != null) return feedbackFailureText('CONFIRM_SYNC_REJECTED');
    if (confirmSyncPending) return feedbackFailureText('CONFIRM_SYNC_PENDING');
    if (!confirmSyncSent) return feedbackFailureText('CONFIRM_SYNC_UNKNOWN');
    return null;
  }

  static TodayTripView? fromMap(Map<Object?, Object?> map) {
    final sessionId = map['sessionId'] as String?;
    if (sessionId == null || sessionId.isEmpty) return null;
    return TodayTripView(
      sessionId: sessionId,
      carparkId: (map['carparkId'] as String?) ?? '',
      carparkName: (map['carparkName'] as String?) ?? '',
      parkedAtEpochMs: (map['parkedAtEpochMs'] as num?)?.toInt() ?? 0,
      status: (map['status'] as String?) ?? 'CANDIDATE',
      confirmSyncPending: map['confirmSyncPending'] == true,
      feedbackSubmitted: map['feedbackSubmitted'] == true,
      confirmSyncSent: map['confirmSyncSent'] == true,
      syncRejected: map['syncRejected'] is String ? map['syncRejected'] as String : null,
    );
  }
}

class TodayTripScreen extends StatefulWidget {
  const TodayTripScreen({super.key, this.store, this.sync});

  final TodayTripStore? store;
  final TodayTripSync? sync;

  @override
  State<TodayTripScreen> createState() => _TodayTripScreenState();
}

class _TodayTripScreenState extends State<TodayTripScreen> {
  List<TodayTripView> _trips = const [];
  bool _loading = true;

  TodayTripStore? _store;
  TodayTripSync? _sync;

  @override
  void initState() {
    super.initState();
    _store = widget.store ?? TripRuntime.instance.store;
    if (_store == null) {
      throw StateError('TripRuntime.store is null');
    }
    _sync = widget.sync ?? TripRuntime.instance.sync;
    _store?.addListener(_onTripsChanged);
    _reload();
  }

  @override
  void dispose() {
    _store?.removeListener(_onTripsChanged);
    super.dispose();
  }

  void _onTripsChanged() {
    _reload();
  }

  Future<void> _reload() async {
    final store = _store;
    if (store == null) {
      if (!mounted) return;
      setState(() {
        _trips = const [];
        _loading = false;
      });
      return;
    }
    try {
      final list = <TodayTripView>[];
      for (final row in store.list(store.nowMs())) {
        final view = TodayTripView.fromMap(row.toJson());
        if (view != null) list.add(view);
      }
      if (!mounted) return;
      setState(() {
        _trips = list;
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _trips = const [];
        _loading = false;
      });
    }
  }

  Future<void> _confirm(String sessionId) async {
    try {
      await _sync?.confirm(sessionId);
      _reload();
    } catch (_) {
      // Silent.
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.surface,
      appBar: AppBar(
        backgroundColor: AppColors.surface,
        title: const Text('今日行程'),
        iconTheme: const IconThemeData(color: AppColors.textPrimary),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _trips.isEmpty
              ? Center(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 76,
                        height: 76,
                        decoration: const BoxDecoration(color: AppColors.surfaceContainerHigh, shape: BoxShape.circle),
                        child: const Icon(Icons.local_parking_rounded, color: AppColors.textTertiary, size: 34),
                      ),
                      const SizedBox(height: 18),
                      const Text(
                        '今日未有行程',
                        key: ValueKey('empty_today_trips'),
                        style: TextStyle(color: AppColors.textSecondary, fontSize: 17, fontWeight: FontWeight.w600),
                      ),
                    ],
                  ),
                )
              : ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
                  itemCount: _trips.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 12),
                  itemBuilder: (context, index) {
                    final trip = _trips[index];
                    return _TripCard(
                      trip: trip,
                      sync: _sync,
                      onConfirm: () => _confirm(trip.sessionId),
                      onFeedbackSubmitted: _reload,
                    );
                  },
                ),
    );
  }
}

class _TripStatusPill extends StatelessWidget {
  const _TripStatusPill({required this.label, this.highlight = false});

  final String label;
  final bool highlight;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 5),
      decoration: BoxDecoration(
        color: highlight ? AppColors.amberSteady : AppColors.surfaceContainerHigh,
        borderRadius: BorderRadius.circular(AppColors.radiusPill),
        border: highlight ? null : Border.all(color: AppColors.outlineVariant, width: 1),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: highlight ? AppColors.onAmber : AppColors.textSecondary,
          fontSize: 12,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

class _TripCard extends StatelessWidget {
  const _TripCard({
    required this.trip,
    required this.sync,
    required this.onConfirm,
    required this.onFeedbackSubmitted,
  });

  final TodayTripView trip;
  final TodayTripSync? sync;
  final VoidCallback onConfirm;
  final VoidCallback onFeedbackSubmitted;

  @override
  Widget build(BuildContext context) {
    final isCandidate = trip.status == 'CANDIDATE';
    final isConfirmed = trip.status == 'CONFIRMED';
    final pillLabel = isCandidate ? '候選' : (trip.feedbackSubmitted ? '已提交' : '已泊妥');
    return Material(
      color: AppColors.surfaceContainer,
      borderRadius: BorderRadius.circular(AppColors.radiusCard),
      clipBehavior: Clip.antiAlias,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppColors.radiusCard),
          border: Border.all(color: AppColors.outlineVariant, width: 1),
        ),
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: isCandidate
                      ? Text(
                          '可能已泊入 ${trip.carparkName}',
                          key: ValueKey('candidate_${trip.sessionId}'),
                          style: const TextStyle(color: AppColors.textPrimary, fontSize: 17, fontWeight: FontWeight.w700, height: 1.3),
                        )
                      : Text(
                          trip.carparkName.isEmpty ? trip.carparkId : trip.carparkName,
                          style: const TextStyle(color: AppColors.textPrimary, fontSize: 17, fontWeight: FontWeight.w700, height: 1.3),
                        ),
                ),
                const SizedBox(width: 10),
                _TripStatusPill(label: pillLabel, highlight: isCandidate),
              ],
            ),
            const SizedBox(height: 12),
            if (isCandidate)
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  key: ValueKey('confirm_${trip.sessionId}'),
                  onPressed: onConfirm,
                  child: const Text('確認已泊妥'),
                ),
              ),
            if (isConfirmed && !trip.feedbackSubmitted && trip.confirmBlockText != null)
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Padding(
                    padding: EdgeInsets.only(top: 1),
                    child: Icon(Icons.error_outline_rounded, color: AppColors.alertBreathing, size: 18),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      trip.confirmBlockText!,
                      key: ValueKey('feedback_blocked_${trip.sessionId}'),
                      style: const TextStyle(color: AppColors.alertBreathing, fontSize: 13.5, height: 1.35),
                    ),
                  ),
                ],
              ),
            if (isConfirmed && !trip.feedbackSubmitted && trip.confirmBlockText == null)
              QuickFeedbackBar(
                key: ValueKey('feedback_${trip.sessionId}'),
                sessionId: trip.sessionId,
                carparkId: trip.carparkId,
                parkedAtEpochMs: trip.parkedAtEpochMs,
                sync: sync,
                onSubmitted: onFeedbackSubmitted,
              ),
            if (isConfirmed && trip.feedbackSubmitted)
              const Row(
                children: [
                  Icon(Icons.check_circle_rounded, color: AppColors.statusVacancyGreen, size: 18),
                  SizedBox(width: 8),
                  Text('已提交反饋', style: TextStyle(color: AppColors.textSecondary, fontSize: 14)),
                ],
              ),
          ],
        ),
      ),
    );
  }
}
