import 'package:copilot/core/constants/app_colors.dart';
import 'package:flutter/material.dart';

/// 新手教學（t1253 現行版，4 頁）：現行流程、示範數據誠實聲明、權限規則、到步流程。
const tutorialPages = <(String, String)>[
  ('點樣用', '輸入目的地 → 撳「出發」→ 開車。離目的地大約 1 km，App 會推介停車場（P）。第 1、2 次確認即刻轉線；第 3 次起要再撳「確認」或者辨識到「好」先轉。未確認可以撳「取消」，舊路線保持。'),
  ('數據同導航', '正常模式用即時數據同 Google 導航。設定入面開 DEMO 先用示範數據。示範卡會標明，唔當即時空位。導航提示跟手機嘅導航語言，App 自己嘅口播先係粵語。'),
  ('權限', '必要：精確位置（只喺行程期間用，唔背景追蹤）。可選：通知、藍牙（偵測熄匙）、咪（辨識可用先聽指令；冇就用畫面掣）。可以喺設定頁隨時改。'),
  ('到步', '藍牙熄匙而且喺目標附近，今日行程先出現「可能已泊入」。撳「確認已泊妥」之後先可以交反饋。手動結束唔會變成已泊妥。清單喺手機，完成當日香港時間午夜前先填得。'),
];

class TutorialScreen extends StatefulWidget {
  const TutorialScreen({super.key});

  @override
  State<TutorialScreen> createState() => _TutorialScreenState();
}

class _TutorialScreenState extends State<TutorialScreen> {
  final _pages = PageController();
  int _index = 0;

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final last = _index == tutorialPages.length - 1;
    return Scaffold(
      backgroundColor: AppColors.surface,
      appBar: AppBar(title: Text('新手教學 ${_index + 1}/${tutorialPages.length}')),
      body: SafeArea(
        bottom: false,
        child: PageView(
          key: const Key('tutorial_pages'),
          controller: _pages,
          onPageChanged: (i) => setState(() => _index = i),
          children: [
            for (var i = 0; i < tutorialPages.length; i++)
              Padding(
                padding: const EdgeInsets.fromLTRB(24, 24, 24, 16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      decoration: BoxDecoration(
                        color: AppColors.surfaceContainerHigh,
                        borderRadius: BorderRadius.circular(AppColors.radiusPill),
                        border: Border.all(color: AppColors.outlineVariant, width: 1),
                      ),
                      child: Text(
                        '第 ${i + 1} 步',
                        style: const TextStyle(color: AppColors.amberSteady, fontSize: 12.5, fontWeight: FontWeight.w700),
                      ),
                    ),
                    const SizedBox(height: 20),
                    Text(
                      tutorialPages[i].$1,
                      style: const TextStyle(color: AppColors.textPrimary, fontSize: 26, fontWeight: FontWeight.w700, height: 1.25),
                    ),
                    const SizedBox(height: 14),
                    Text(
                      tutorialPages[i].$2,
                      style: const TextStyle(color: AppColors.textSecondary, fontSize: 16, height: 1.6),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 8, 24, 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (var i = 0; i < tutorialPages.length; i++)
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 180),
                      curve: Curves.easeOut,
                      width: i == _index ? 24 : 8,
                      height: 8,
                      margin: const EdgeInsets.symmetric(horizontal: 3),
                      decoration: BoxDecoration(
                        color: i == _index ? AppColors.amberSteady : AppColors.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(4),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 16),
              SizedBox(
                width: double.infinity,
                height: 52,
                child: FilledButton(
                  key: const Key('tutorial_next'),
                  onPressed: () {
                    if (last) {
                      Navigator.of(context).pop();
                    } else {
                      _pages.nextPage(duration: const Duration(milliseconds: 200), curve: Curves.easeOut);
                    }
                  },
                  child: Text(last ? '完成' : '下一頁'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
