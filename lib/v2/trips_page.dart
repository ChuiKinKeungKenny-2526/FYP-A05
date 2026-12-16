import 'dart:convert';

import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_config.dart';
import 'package:copilot/core/trip/today_trip_store.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:flutter/material.dart';

import 'theme.dart';
import 'widgets.dart';

class V2TripView {
  V2TripView({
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

  static V2TripView? fromMap(Map<Object?, Object?> map) {
    final sessionId = map['sessionId'] as String?;
    if (sessionId == null || sessionId.isEmpty) return null;
    return V2TripView(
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

/// 今日行程「收據」頁：候選 → 確認已泊妥 → 三格反饋＋狀況標籤 → 已提交。
class TripsPage extends StatefulWidget {
  const TripsPage({
    super.key,
    this.store,
    this.sync,
    this.demoReportMode,
    this.demoScenarioId,
  });

  final TodayTripStore? store;
  final TodayTripSync? sync;
  final bool? demoReportMode;
  final String? demoScenarioId;

  @override
  State<TripsPage> createState() => _TripsPageState();
}

class _TripsPageState extends State<TripsPage> {
  List<V2TripView> _trips = const [];
  final Set<String> _demoSubmittedSessionIds = <String>{};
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
  void didUpdateWidget(covariant TripsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextStore = widget.store ?? TripRuntime.instance.store;
    final nextSync = widget.sync ?? TripRuntime.instance.sync;
    if (!identical(_store, nextStore) || !identical(_sync, nextSync)) {
      _store?.removeListener(_onTripsChanged);
      _store = nextStore;
      _sync = nextSync;
      _store?.addListener(_onTripsChanged);
      _reload();
    }
  }

  @override
  void dispose() {
    _store?.removeListener(_onTripsChanged);
    super.dispose();
  }

  void _onTripsChanged() {
    _reload();
  }

  void _onFeedbackSubmitted(String sessionId, {required bool demoIsolated}) {
    if (demoIsolated) {
      _demoSubmittedSessionIds.add(sessionId);
    }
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
      final list = <V2TripView>[];
      for (final row in store.list(store.nowMs())) {
        final view = V2TripView.fromMap(row.toJson());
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
      backgroundColor: V2.canvas,
      appBar: AppBar(title: const Text('今日行程')),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _trips.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 36),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 92,
                          height: 92,
                          decoration: BoxDecoration(
                            color: V2.panel,
                            shape: BoxShape.circle,
                            border: Border.all(color: V2.hairline, width: 1),
                          ),
                          child: const Icon(Icons.local_parking_rounded, color: V2.textMuted, size: 40),
                        ),
                        const SizedBox(height: 22),
                        const Text(
                          '今日未有行程',
                          key: ValueKey('empty_today_trips'),
                          style: TextStyle(color: V2.text, fontSize: 20, fontWeight: FontWeight.w800),
                        ),
                        const SizedBox(height: 8),
                        const Text(
                          '泊好車、撳「確認已泊妥」之後，呢度會出現你嘅行程同反饋表。',
                          textAlign: TextAlign.center,
                          style: TextStyle(color: V2.textMuted, fontSize: 14, height: 1.5),
                        ),
                      ],
                    ),
                  ),
                )
              : ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
                  itemCount: _trips.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 14),
                  itemBuilder: (context, index) {
                    final trip = _trips[index];
                    return _TripReceipt(
                      trip: trip,
                      sync: _sync,
                      demoReportMode: widget.demoReportMode,
                      demoScenarioId: widget.demoScenarioId,
                      submittedAsDemo: _demoSubmittedSessionIds.contains(trip.sessionId),
                      onConfirm: () => _confirm(trip.sessionId),
                      onFeedbackSubmitted: (demoIsolated) => _onFeedbackSubmitted(trip.sessionId, demoIsolated: demoIsolated),
                    );
                  },
                ),
    );
  }
}

class _TripReceipt extends StatelessWidget {
  const _TripReceipt({
    required this.trip,
    required this.sync,
    required this.demoReportMode,
    required this.demoScenarioId,
    required this.submittedAsDemo,
    required this.onConfirm,
    required this.onFeedbackSubmitted,
  });

  final V2TripView trip;
  final TodayTripSync? sync;
  final bool? demoReportMode;
  final String? demoScenarioId;
  final bool submittedAsDemo;
  final VoidCallback onConfirm;
  final ValueChanged<bool> onFeedbackSubmitted;

  @override
  Widget build(BuildContext context) {
    final isCandidate = trip.status == 'CANDIDATE';
    final isConfirmed = trip.status == 'CONFIRMED';
    final pillText = isCandidate ? '候選' : (trip.feedbackSubmitted ? '已提交' : '已泊妥');
    return V2Panel(
      padding: const EdgeInsets.all(18),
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
                        style: const TextStyle(color: V2.text, fontSize: 20, fontWeight: FontWeight.w800, height: 1.3),
                      )
                    : Text(
                        trip.carparkName.isEmpty ? trip.carparkId : trip.carparkName,
                        style: const TextStyle(color: V2.text, fontSize: 20, fontWeight: FontWeight.w800, height: 1.3),
                      ),
              ),
              const SizedBox(width: 10),
              V2Pill(
                label: pillText,
                foreground: isCandidate ? V2.onSignal : V2.textSecondary,
                background: isCandidate ? V2.signal : V2.panelRaised,
                borderColor: isCandidate ? Colors.transparent : V2.hairline,
              ),
            ],
          ),
          const SizedBox(height: 14),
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
                  child: Icon(Icons.error_outline_rounded, color: V2.notice, size: 18),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    trip.confirmBlockText!,
                    key: ValueKey('feedback_blocked_${trip.sessionId}'),
                    style: const TextStyle(color: V2.notice, fontSize: 14, fontWeight: FontWeight.w600, height: 1.4),
                  ),
                ),
              ],
            ),
          if (isConfirmed && !trip.feedbackSubmitted && trip.confirmBlockText == null)
            V2FeedbackBar(
              key: ValueKey('feedback_${trip.sessionId}'),
              sessionId: trip.sessionId,
              carparkId: trip.carparkId,
              parkedAtEpochMs: trip.parkedAtEpochMs,
              sync: sync,
              demoReportMode: demoReportMode,
              demoScenarioId: demoScenarioId,
              onSubmittedOutcome: onFeedbackSubmitted,
            ),
          if (isConfirmed && trip.feedbackSubmitted)
            Row(
              children: [
                const Icon(Icons.check_circle_rounded, color: V2.vacancyGo, size: 19),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    submittedAsDemo ? '已提交至示範紀錄（唔影響正式資料）' : '已提交反饋',
                    style: const TextStyle(color: V2.textSecondary, fontSize: 15, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

const Map<String, String> _ratingLabels = {'GOOD': '好', 'OK': '一般', 'BAD': '差'};
const Map<String, String> _perkLabels = {'VALID': '有效', 'INVALID': '無效', 'NONE': '冇優惠'};

String _tagLabel(String tag) => _ratingLabels[tag] ?? _perkLabels[tag] ?? tag;

class _ChoicePill extends StatelessWidget {
  const _ChoicePill({
    super.key,
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: selected ? V2.signal : V2.panelRaised,
      shape: StadiumBorder(side: BorderSide(color: selected ? Colors.transparent : V2.hairline, width: 1)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: SizedBox(
          height: 48,
          child: Center(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                color: selected ? V2.onSignal : V2.text,
                fontSize: 15,
                fontWeight: FontWeight.w800,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// 三格反饋＋可選現場狀況標籤：整體評價、優惠狀態、現場狀況（最多 3 項）、備註、提交。wire value 照舊英文 code。
class V2FeedbackBar extends StatefulWidget {
  const V2FeedbackBar({
    super.key,
    required this.sessionId,
    required this.carparkId,
    required this.parkedAtEpochMs,
    this.sync,
    this.demoReportMode,
    this.demoScenarioId,
    this.onSubmitted,
    this.onSubmittedOutcome,
  });

  final String sessionId;
  final String carparkId;
  final int parkedAtEpochMs;
  final TodayTripSync? sync;
  final bool? demoReportMode;
  final String? demoScenarioId;
  final VoidCallback? onSubmitted;
  final ValueChanged<bool>? onSubmittedOutcome;

  @override
  State<V2FeedbackBar> createState() => _V2FeedbackBarState();
}

class _V2FeedbackBarState extends State<V2FeedbackBar> {
  String? _selectedRatingTag;
  String? _selectedPerkStatusTag;
  final List<String> _selectedIssueTags = <String>[];
  late final TextEditingController _notesController;
  bool _submitting = false;
  String? _failureText;

  @override
  void initState() {
    super.initState();
    _notesController = TextEditingController();
  }

  @override
  void dispose() {
    _notesController.dispose();
    super.dispose();
  }

  bool get _canSubmit => !_submitting && _selectedRatingTag != null && _selectedPerkStatusTag != null;

  void _toggleIssueTag(String code) {
    setState(() {
      if (_selectedIssueTags.contains(code)) {
        _selectedIssueTags.remove(code);
      } else if (_selectedIssueTags.length < AppConfig.tripIssueTagsMaxCount) {
        _selectedIssueTags.add(code);
      }
    });
  }

  Future<void> _submit() async {
    if (!_canSubmit) return;
    setState(() {
      _submitting = true;
      _failureText = null;
    });
    final notes = _notesController.text;
    final truncated = notes.length > AppConfig.tripPerkNotesMaxChars
        ? notes.substring(0, AppConfig.tripPerkNotesMaxChars)
        : notes;
    final payload = <String, dynamic>{
      'session_id': widget.sessionId,
      'carpark_id': widget.carparkId,
      'rating_tag': _selectedRatingTag,
      'perk_status_tag': _selectedPerkStatusTag,
      'perk_notes': truncated,
      'trip_timestamp': widget.parkedAtEpochMs ~/ 1000,
      if (_selectedIssueTags.isNotEmpty) 'issue_tags': List<String>.from(_selectedIssueTags),
    };
    // RT-3: snake_case JSON; no photo_url key.
    final json = jsonEncode(payload);
    try {
      final outcome = await widget.sync?.submitReport(
        json,
        forceDemoRoute: widget.demoReportMode,
        scenarioId: widget.demoScenarioId,
      );
      if (outcome != null && outcome.posted) {
        if (mounted && outcome.demoIsolated) {
          ScaffoldMessenger.maybeOf(context)?.showSnackBar(
            const SnackBar(content: Text('已提交至示範紀錄（唔影響正式資料）')),
          );
        }
        widget.onSubmittedOutcome?.call(outcome.demoIsolated);
        widget.onSubmitted?.call();
      } else if (mounted) {
        setState(() => _failureText = feedbackFailureText(outcome?.reason));
      }
    } catch (_) {
      if (mounted) setState(() => _failureText = feedbackFailureText('NETWORK_OR_HTTP'));
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  Widget _label(String text) => Text(
        text,
        style: const TextStyle(color: V2.textSecondary, fontSize: 13.5, fontWeight: FontWeight.w700, letterSpacing: 0.2),
      );

  @override
  Widget build(BuildContext context) {
    final limitReached = _selectedIssueTags.length >= AppConfig.tripIssueTagsMaxCount;
    return ListenableBuilder(
      listenable: Listenable.merge([
        TripRuntime.instance.generation,
        TripRuntime.instance.tagDemoEnabledNotifier,
      ]),
      builder: (context, _) {
        final demoIsolated = widget.demoReportMode ?? TripRuntime.instance.anyDemoActive;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (demoIsolated) ...[
              Container(
                key: const ValueKey('demo_report_notice'),
                width: double.infinity,
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: V2.noticePanel,
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: V2.signal.withValues(alpha: 0.55), width: 1),
                ),
                child: const Text(
                  '示範模式：反饋只會寫入示範紀錄，唔影響正式資料',
                  style: TextStyle(color: V2.signal, fontSize: 12, fontWeight: FontWeight.w700),
                ),
              ),
              const SizedBox(height: 10),
            ],
            _label('呢個場好唔好泊？'),
            const SizedBox(height: 8),
            Row(
              children: [
                for (final tag in AppConfig.tripRatingTags) ...[
                  if (tag != AppConfig.tripRatingTags.first) const SizedBox(width: 10),
                  Expanded(
                    child: _ChoicePill(
                      key: ValueKey('rating_$tag'),
                      label: _tagLabel(tag),
                      selected: _selectedRatingTag == tag,
                      onTap: () => setState(() => _selectedRatingTag = tag),
                    ),
                  ),
                ],
              ],
            ),
            const SizedBox(height: 12),
            _label('優惠狀態'),
            const SizedBox(height: 8),
            Row(
              children: [
                for (final tag in AppConfig.tripPerkStatusTags) ...[
                  if (tag != AppConfig.tripPerkStatusTags.first) const SizedBox(width: 10),
                  Expanded(
                    child: _ChoicePill(
                      key: ValueKey('perk_$tag'),
                      label: _tagLabel(tag),
                      selected: _selectedPerkStatusTag == tag,
                      onTap: () => setState(() => _selectedPerkStatusTag = tag),
                    ),
                  ),
                ],
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                _label('現場狀況（選填，最多 ${AppConfig.tripIssueTagsMaxCount} 項）'),
                const Spacer(),
                Text(
                  limitReached ? '已選上限 ${AppConfig.tripIssueTagsMaxCount} 項' : '${_selectedIssueTags.length}/${AppConfig.tripIssueTagsMaxCount}',
                  key: limitReached ? const ValueKey('issue_tags_limit_hint') : const ValueKey('issue_tags_count'),
                  style: TextStyle(
                    color: limitReached ? V2.signal : V2.textMuted,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final code in AppConfig.tripIssueTagCodes)
                  _IssueTagChip(
                    key: ValueKey('issue_tag_$code'),
                    label: AppConfig.tripIssueTagLabels[code] ?? code,
                    selected: _selectedIssueTags.contains(code),
                    enabled: _selectedIssueTags.contains(code) || !limitReached,
                    onTap: () => _toggleIssueTag(code),
                  ),
              ],
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('perk_notes'),
              controller: _notesController,
              maxLength: AppConfig.tripPerkNotesMaxChars,
              style: const TextStyle(color: V2.text, fontSize: 15),
              cursorColor: V2.signal,
              decoration: const InputDecoration(
                isDense: true,
                contentPadding: EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                hintText: '備註（選填）',
                hintStyle: TextStyle(color: V2.textMuted),
              ),
            ),
            if (_failureText != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Padding(
                      padding: EdgeInsets.only(top: 1),
                      child: Icon(Icons.error_outline_rounded, size: 17, color: V2.notice),
                    ),
                    const SizedBox(width: 7),
                    Expanded(
                      child: Text(
                        _failureText!,
                        key: const ValueKey('feedback_failure'),
                        style: const TextStyle(color: V2.notice, fontSize: 13.5, fontWeight: FontWeight.w600, height: 1.35),
                      ),
                    ),
                  ],
                ),
              ),
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton(
                key: const ValueKey('submit_feedback'),
                style: FilledButton.styleFrom(
                  minimumSize: const Size(0, 50),
                  padding: const EdgeInsets.symmetric(horizontal: 28),
                  textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
                ),
                onPressed: _canSubmit ? () { _submit(); } : null,
                child: _submitting
                    ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Text('提交反饋'),
              ),
            ),
          ],
        );
      },
    );
  }
}

class _IssueTagChip extends StatelessWidget {
  const _IssueTagChip({
    super.key,
    required this.label,
    required this.selected,
    required this.enabled,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final bool enabled;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final bg = selected ? V2.signal : (enabled ? V2.panelRaised : V2.panel);
    final fg = selected ? V2.onSignal : (enabled ? V2.textSecondary : V2.textMuted.withValues(alpha: 0.45));
    final border = selected ? Colors.transparent : (enabled ? V2.hairline : V2.hairlineSoft);
    return Material(
      color: bg,
      shape: StadiumBorder(side: BorderSide(color: border, width: 1)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: enabled ? onTap : null,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          child: Text(
            label,
            style: TextStyle(
              color: fg,
              fontSize: 12,
              fontWeight: selected ? FontWeight.w800 : FontWeight.w600,
              height: 1.2,
            ),
          ),
        ),
      ),
    );
  }
}
