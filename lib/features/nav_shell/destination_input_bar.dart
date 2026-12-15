import 'package:copilot/core/constants/app_colors.dart';
import 'package:flutter/material.dart';

/// Google Maps 風格膠囊搜尋欄：左邊放大鏡、中間輸入終點、右邊 amber「去」掣。
class DestinationInputBar extends StatefulWidget {
  const DestinationInputBar({super.key, required this.onSubmit});

  final Future<void> Function(String raw) onSubmit;

  @override
  State<DestinationInputBar> createState() => _DestinationInputBarState();
}

class _DestinationInputBarState extends State<DestinationInputBar> {
  final TextEditingController _text = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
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
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 6),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: AppColors.surfaceContainer,
          borderRadius: BorderRadius.circular(AppColors.radiusPill),
          boxShadow: AppColors.floatingShadow,
        ),
        child: SizedBox(
          height: 56,
          child: Row(
            children: [
              const SizedBox(width: 16),
              const Icon(Icons.search_rounded, color: AppColors.textSecondary, size: 24),
              const SizedBox(width: 10),
              Expanded(
                child: TextField(
                  key: const Key('destination_field'),
                  controller: _text,
                  style: const TextStyle(color: AppColors.textPrimary, fontSize: 17),
                  cursorColor: AppColors.amberSteady,
                  decoration: const InputDecoration(
                    hintText: '終點',
                    hintStyle: TextStyle(color: AppColors.textTertiary, fontSize: 17),
                    filled: false,
                    isDense: true,
                    contentPadding: EdgeInsets.zero,
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    disabledBorder: InputBorder.none,
                  ),
                  textInputAction: TextInputAction.done,
                  onSubmitted: (_) => _submit(),
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(left: 6, right: 6),
                child: FilledButton(
                  key: const Key('destination_submit'),
                  onPressed: _busy ? null : _submit,
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(60, 44),
                    padding: const EdgeInsets.symmetric(horizontal: 20),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                  ),
                  child: const Text('去'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
