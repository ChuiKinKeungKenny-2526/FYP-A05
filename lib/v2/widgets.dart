import 'package:flutter/material.dart';

import 'theme.dart';

/// 模式標籤：永遠如實顯示實際數據／導航來源；DEMO 用 signal 色，正常用石墨色。
class ModeBadge extends StatelessWidget {
  const ModeBadge({super.key, required this.marker, required this.demo});

  final String marker;
  final bool demo;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: demo ? V2.signal : V2.panelRaised,
      shape: StadiumBorder(
        side: BorderSide(color: demo ? Colors.transparent : V2.hairline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        child: Text(
          marker,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
            color: demo ? V2.onSignal : V2.text,
            fontSize: 12,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.05,
          ),
        ),
      ),
    );
  }
}

/// 石墨儀表面板（tonal 層次 + hairline 邊，Material 祖先令 ListTile ripple 正常）。
class V2Panel extends StatelessWidget {
  const V2Panel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.radius = V2.rPanel,
    this.raised = false,
    this.side = true,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final bool raised;
  final bool side;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: raised ? V2.panelRaised : V2.panel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(radius),
        side: side ? BorderSide(color: V2.hairline, width: 1) : BorderSide.none,
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(padding: padding, child: child),
    );
  }
}

/// 小 pill 標籤（狀態、倒數、警告共用）。
class V2Pill extends StatelessWidget {
  const V2Pill({
    super.key,
    required this.label,
    this.foreground,
    this.background,
    this.borderColor,
    this.leading,
    this.textKey,
  });

  final String label;
  final Color? foreground;
  final Color? background;
  final Color? borderColor;
  final Widget? leading;
  final Key? textKey;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
      decoration: BoxDecoration(
        color: background ?? V2.panelRaised,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: borderColor ?? V2.hairlineSoft, width: 1),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (leading != null) ...[leading!, const SizedBox(width: 7)],
          Flexible(
            child: Text(
              label,
              key: textKey,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: foreground ?? V2.textSecondary, fontSize: 12.5, fontWeight: FontWeight.w700, height: 1.2),
            ),
          ),
        ],
      ),
    );
  }
}

/// 會呼吸嘅小燈（警示／待回應先用；系統關咗動畫就靜態）。
class BreathingDot extends StatefulWidget {
  const BreathingDot({super.key, required this.color, this.size = 10});

  final Color color;
  final double size;

  @override
  State<BreathingDot> createState() => _BreathingDotState();
}

class _BreathingDotState extends State<BreathingDot> with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1150),
  );
  late final Animation<double> _opacity = Tween<double>(begin: 1, end: 0.35).animate(
    CurvedAnimation(parent: _controller, curve: Curves.easeInOut),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final still = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (still) {
      _controller.stop();
      _controller.value = 0;
    } else if (!_controller.isAnimating) {
      _controller.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return FadeTransition(
      opacity: _opacity,
      child: Container(
        width: widget.size,
        height: widget.size,
        decoration: BoxDecoration(color: widget.color, shape: BoxShape.circle),
      ),
    );
  }
}

/// 圓形動作掣嘅狀態外框（目前只用於主泊車 `P` 掣，避免全部掣一齊閃）。
class RailButtonRing {
  const RailButtonRing({
    required this.color,
    required this.width,
    this.breathing = false,
    this.breathDuration = const Duration(milliseconds: 1150),
    this.ringKey,
  });

  final Color color;
  final double width;
  final bool breathing;
  final Duration breathDuration;
  final Key? ringKey;
}

class _RailStatusRing extends StatefulWidget {
  const _RailStatusRing({required this.ring});

  final RailButtonRing ring;

  @override
  State<_RailStatusRing> createState() => _RailStatusRingState();
}

class _RailStatusRingState extends State<_RailStatusRing> with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: widget.ring.breathDuration,
  );
  late final Animation<double> _opacity = Tween<double>(begin: 1.0, end: 0.28).animate(
    CurvedAnimation(parent: _controller, curve: Curves.easeInOut),
  );

  void _syncAnimation() {
    final still = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (_controller.duration != widget.ring.breathDuration) {
      _controller.duration = widget.ring.breathDuration;
    }
    if (widget.ring.breathing && !still) {
      if (!_controller.isAnimating) _controller.repeat(reverse: true);
    } else {
      _controller.stop();
      _controller.value = 0;
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncAnimation();
  }

  @override
  void didUpdateWidget(covariant _RailStatusRing oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ring.breathing != widget.ring.breathing ||
        oldWidget.ring.breathDuration != widget.ring.breathDuration) {
      _syncAnimation();
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final circle = Container(
      key: widget.ring.ringKey,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: V2.canvas.withValues(alpha: 0.85),
        border: Border.all(color: widget.ring.color, width: widget.ring.width),
      ),
    );
    if (!widget.ring.breathing) return circle;
    return FadeTransition(opacity: _opacity, child: circle);
  }
}

/// 行程中右側圓形動作掣（52dp、有 tooltip、撳落有 0.92 縮放回饋）。
class RailButton extends StatefulWidget {
  const RailButton({
    super.key,
    required this.buttonKey,
    required this.tooltip,
    required this.icon,
    required this.onTap,
    this.badge,
    this.caption,
    this.emphasis = false,
    this.foreground,
    this.statusRing,
  });

  final Key buttonKey;
  final String tooltip;
  final IconData icon;
  final VoidCallback onTap;
  final int? badge;

  /// 掣下面嘅細標籤（車內一眼睇明用途）；null＝唔顯示。
  final String? caption;

  /// 主要動作（泊車 P）用 signal 實心。
  final bool emphasis;
  final Color? foreground;

  /// 選用嘅狀態外框（只加喺主泊車 P 掣，唔影響其他按鈕）。
  final RailButtonRing? statusRing;

  @override
  State<RailButton> createState() => _RailButtonState();
}

class _RailButtonState extends State<RailButton> {
  bool _pressed = false;

  void _setPressed(bool value) {
    if (_pressed != value && mounted) setState(() => _pressed = value);
  }

  @override
  Widget build(BuildContext context) {
    final bg = widget.emphasis ? V2.signal : V2.panel;
    final fg = widget.foreground ?? (widget.emphasis ? V2.onSignal : V2.text);
    final ring = widget.statusRing;
    final button = SizedBox(
      width: 52,
      height: 52,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          AnimatedScale(
            scale: _pressed ? 0.92 : 1,
            duration: const Duration(milliseconds: 90),
            curve: Curves.easeOut,
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                if (ring != null)
                  Positioned(
                    left: -3.5,
                    right: -3.5,
                    top: -3.5,
                    bottom: -3.5,
                    child: IgnorePointer(
                      child: _RailStatusRing(ring: ring),
                    ),
                  ),
                Material(
                  color: bg,
                  shape: CircleBorder(side: BorderSide(color: widget.emphasis ? Colors.transparent : V2.hairline, width: 1)),
                  clipBehavior: Clip.antiAlias,
                  child: Tooltip(
                    message: widget.tooltip,
                    child: Listener(
                      onPointerDown: (_) => _setPressed(true),
                      onPointerUp: (_) => _setPressed(false),
                      onPointerCancel: (_) => _setPressed(false),
                      child: InkWell(
                        key: widget.buttonKey,
                        customBorder: const CircleBorder(),
                        onTap: widget.onTap,
                        child: SizedBox(
                          width: 52,
                          height: 52,
                          child: Icon(widget.icon, color: fg, size: 25),
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (widget.badge != null && widget.badge! > 0)
            Positioned(
              right: -5,
              top: -5,
              child: IgnorePointer(
                child: Container(
                  constraints: const BoxConstraints(minWidth: 22, minHeight: 22),
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: widget.emphasis ? V2.onSignal : V2.signal,
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: bg, width: 2),
                  ),
                  child: Text(
                    '${widget.badge}',
                    style: TextStyle(
                      color: widget.emphasis ? V2.signal : V2.onSignal,
                      fontSize: 11,
                      fontWeight: FontWeight.w800,
                      height: 1.1,
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
    final caption = widget.caption;
    if (caption == null) return button;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        button,
        const SizedBox(height: 4),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
          decoration: BoxDecoration(
            color: widget.emphasis ? V2.signal : V2.panel,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: widget.emphasis ? Colors.transparent : V2.hairline, width: 1),
          ),
          child: Text(
            caption,
            style: TextStyle(
              color: widget.emphasis ? V2.onSignal : V2.text,
              fontSize: 10.5,
              fontWeight: FontWeight.w800,
              height: 1.3,
              letterSpacing: 0.2,
            ),
          ),
        ),
      ],
    );
  }
}

/// 頁面小標（用於分組資料，不用於標題上面）。
class V2GroupLabel extends StatelessWidget {
  const V2GroupLabel(this.text, {super.key});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(6, 22, 6, 10),
      child: Text(
        text,
        style: TextStyle(color: V2.textMuted, fontSize: 12.5, fontWeight: FontWeight.w700, letterSpacing: 0.5),
      ),
    );
  }
}
