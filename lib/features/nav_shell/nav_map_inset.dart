import 'package:flutter/material.dart';

/// Navigation SDK footer（「8 min / 2.7 km」那條）畫在地圖 view 最底，
/// edge-to-edge 之下會同 Android 系統導航列重疊。GoogleMap.setPadding 推唔到
/// footer，所以直接收窄整個 map view 底部，footer 就升到系統導航列上面。
double navMapBottomInset(BuildContext context) {
  // 三鍵機 viewPadding 有時報 0，用 48 做下限，再留 12 緩衝。
  final inset = MediaQuery.viewPaddingOf(context).bottom;
  return (inset > 40 ? inset : 48.0) + 12;
}

class NavMapInset extends StatelessWidget {
  const NavMapInset({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final bottom = navMapBottomInset(context);
    return Padding(
      padding: EdgeInsets.only(bottom: bottom),
      child: child,
    );
  }
}
