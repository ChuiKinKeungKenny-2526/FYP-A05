import 'package:copilot/core/constants/app_colors.dart';
import 'package:flutter/material.dart';

/// 行程中五個圓形 FAB（Google Maps 風格）：52dp 深色圓、白 icon、右上 pill badge。
class InTripCircularChrome extends StatelessWidget {
  const InTripCircularChrome({
    super.key,
    required this.cardCount,
    required this.cardsOpen,
    required this.muted,
    required this.onCompass,
    required this.onPark,
    required this.onCards,
    required this.onMute,
    required this.onExit,
  });

  final int cardCount;
  final bool cardsOpen;
  final bool muted;
  final VoidCallback onCompass;
  final VoidCallback onPark;
  final VoidCallback onCards;
  final VoidCallback onMute;
  final VoidCallback onExit;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 8),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceEvenly,
        children: [
          _CircleButton(
            buttonKey: const Key('chrome_compass'),
            tooltip: '羅盤',
            icon: Icons.explore_outlined,
            onTap: onCompass,
          ),
          _CircleButton(
            buttonKey: const Key('chrome_park'),
            tooltip: '搵位',
            icon: Icons.local_parking_rounded,
            onTap: onPark,
          ),
          _CircleButton(
            buttonKey: const Key('chrome_cards'),
            tooltip: '車場',
            icon: cardsOpen ? Icons.expand_more_rounded : Icons.expand_less_rounded,
            badge: cardCount,
            onTap: onCards,
          ),
          _CircleButton(
            buttonKey: const Key('chrome_mute'),
            tooltip: muted ? '轉彎聲' : '靜音',
            icon: muted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
            onTap: onMute,
          ),
          _CircleButton(
            buttonKey: const Key('chrome_exit'),
            tooltip: '結束',
            icon: Icons.close_rounded,
            onTap: onExit,
          ),
        ],
      ),
    );
  }
}

class _CircleButton extends StatelessWidget {
  const _CircleButton({
    required this.buttonKey,
    required this.tooltip,
    required this.icon,
    required this.onTap,
    this.badge,
  });

  final Key buttonKey;
  final String tooltip;
  final IconData icon;
  final VoidCallback onTap;
  final int? badge;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 52,
      height: 52,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Material(
            color: AppColors.surfaceContainer,
            elevation: 4,
            shadowColor: Colors.black,
            shape: const CircleBorder(side: BorderSide(color: AppColors.outlineVariant, width: 1)),
            child: IconButton(
              key: buttonKey,
              tooltip: tooltip,
              onPressed: onTap,
              padding: EdgeInsets.zero,
              iconSize: 24,
              icon: Icon(icon, color: AppColors.textPrimary),
            ),
          ),
          if (badge != null && badge! > 0)
            Positioned(
              right: -4,
              top: -4,
              child: IgnorePointer(
                child: Container(
                  constraints: const BoxConstraints(minWidth: 22, minHeight: 22),
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: AppColors.amberSteady,
                    borderRadius: BorderRadius.circular(AppColors.radiusPill),
                    border: Border.all(color: AppColors.surfaceContainer, width: 2),
                  ),
                  child: Text(
                    '$badge',
                    style: const TextStyle(color: AppColors.onAmber, fontSize: 11, fontWeight: FontWeight.w800, height: 1.1),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
