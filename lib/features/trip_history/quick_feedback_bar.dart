import 'dart:convert';

import 'package:copilot/core/constants/app_colors.dart';
import 'package:copilot/core/constants/app_config.dart';
import 'package:copilot/core/trip/today_trip_sync.dart';
import 'package:flutter/material.dart';

/// 介面顯示用粵語標籤；wire value（GOOD／VALID…）照舊送 API，key 亦照舊用英文 code。
const Map<String, String> _ratingLabels = {'GOOD': '好', 'OK': '一般', 'BAD': '差'};
const Map<String, String> _perkLabels = {'VALID': '有效', 'INVALID': '無效', 'NONE': '冇優惠'};

String _tagLabel(String tag) => _ratingLabels[tag] ?? _perkLabels[tag] ?? tag;

/// Three-slot feedback bar for a confirmed today-trip row (RT-7 StatefulWidget).
class QuickFeedbackBar extends StatefulWidget {
  const QuickFeedbackBar({
    super.key,
    required this.sessionId,
    required this.carparkId,
    required this.parkedAtEpochMs,
    this.sync,
    this.onSubmitted,
  });

  final String sessionId;
  final String carparkId;
  final int parkedAtEpochMs;
  final TodayTripSync? sync;
  final VoidCallback? onSubmitted;

  @override
  State<QuickFeedbackBar> createState() => _QuickFeedbackBarState();
}

class _QuickFeedbackBarState extends State<QuickFeedbackBar> {
  String? _selectedRatingTag;
  String? _selectedPerkStatusTag;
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

  bool get _canSubmit =>
      !_submitting && _selectedRatingTag != null && _selectedPerkStatusTag != null;

  Future<void> _submit() async {
    if (!_canSubmit) return;
    setState(() => _submitting = true);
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
    };
    // RT-3: snake_case JSON; no photo_url key.
    final json = jsonEncode(payload);
    try {
      final outcome = await widget.sync?.submitReport(json);
      if (outcome != null && outcome.posted) {
        widget.onSubmitted?.call();
      } else if (mounted) {
        setState(() => _failureText = feedbackFailureText(outcome?.reason));
      }
    } catch (_) {
      if (mounted) setState(() => _failureText = feedbackFailureText('NETWORK_OR_HTTP'));
    } finally {
      if (mounted) {
        setState(() => _submitting = false);
      }
    }
  }

  Widget _chipRow({
    required String caption,
    required List<String> tags,
    required String? selected,
    required ValueChanged<String> onSelected,
    required String keyPrefix,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          caption,
          style: const TextStyle(color: AppColors.textTertiary, fontSize: 12.5, fontWeight: FontWeight.w700, letterSpacing: 0.3),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final tag in tags)
              Builder(
                builder: (context) {
                  final isSelected = selected == tag;
                  return ChoiceChip(
                    key: ValueKey('$keyPrefix$tag'),
                    label: Text(_tagLabel(tag)),
                    selected: isSelected,
                    labelStyle: TextStyle(
                      color: isSelected ? AppColors.onAmber : AppColors.textPrimary,
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                    ),
                    onSelected: (_) => onSelected(tag),
                  );
                },
              ),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _chipRow(
          caption: '整體評價',
          tags: AppConfig.tripRatingTags,
          selected: _selectedRatingTag,
          keyPrefix: 'rating_',
          onSelected: (tag) => setState(() => _selectedRatingTag = tag),
        ),
        const SizedBox(height: 14),
        _chipRow(
          caption: '優惠狀態',
          tags: AppConfig.tripPerkStatusTags,
          selected: _selectedPerkStatusTag,
          keyPrefix: 'perk_',
          onSelected: (tag) => setState(() => _selectedPerkStatusTag = tag),
        ),
        const SizedBox(height: 14),
        TextField(
          key: const ValueKey('perk_notes'),
          controller: _notesController,
          maxLength: AppConfig.tripPerkNotesMaxChars,
          style: const TextStyle(color: AppColors.textPrimary, fontSize: 14.5),
          cursorColor: AppColors.amberSteady,
          decoration: const InputDecoration(
            hintText: '備註（選填）',
            hintStyle: TextStyle(color: AppColors.textTertiary),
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
                  child: Icon(Icons.error_outline_rounded, size: 16, color: AppColors.alertBreathing),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    _failureText!,
                    key: const ValueKey('feedback_failure'),
                    style: const TextStyle(color: AppColors.alertBreathing, fontSize: 13, height: 1.35),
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
              minimumSize: const Size(0, 44),
              padding: const EdgeInsets.symmetric(horizontal: 24),
              textStyle: const TextStyle(fontSize: 14.5, fontWeight: FontWeight.w700),
            ),
            onPressed: _canSubmit ? () { _submit(); } : null,
            child: _submitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2)
                  )
                : const Text('提交反饋'),
          ),
        ),
      ],
    );
  }
}
