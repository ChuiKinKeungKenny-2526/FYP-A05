import 'package:copilot/core/constants/app_colors.dart';
import 'package:flutter/material.dart';

/// Phase 2：地圖分頁嘅行動列。主按鈕「出發」（A-2，amber 實心）；次按鈕「現場即泊」（StartupEntry.onSite）。
/// 今日行程已搬去底部分頁，唔再喺呢度。外框浮卡由 [IgnitionScreen] 提供。
class PreTripBottomBar extends StatelessWidget {
  const PreTripBottomBar({
    super.key,
    required this.onDepart,
    required this.onHere,
  });

  final VoidCallback onDepart;
  final VoidCallback onHere;

  @override
  Widget build(BuildContext context) {
    return Material(
      key: const Key('map_actions'),
      color: Colors.transparent,
      child: Row(
        children: [
          Expanded(
            flex: 2,
            child: FilledButton(
              key: const Key('map_depart'),
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(52),
                padding: const EdgeInsets.symmetric(horizontal: 16),
                shape: const StadiumBorder(),
                textStyle: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
              ),
              onPressed: onDepart,
              child: const Text('出發'),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: OutlinedButton(
              key: const Key('map_on_site'),
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(52),
                padding: const EdgeInsets.symmetric(horizontal: 12),
                shape: const StadiumBorder(),
                foregroundColor: AppColors.textPrimary,
                side: const BorderSide(color: AppColors.outline, width: 1.2),
                textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
              ),
              onPressed: onHere,
              child: const Text('現場即泊'),
            ),
          ),
        ],
      ),
    );
  }
}
