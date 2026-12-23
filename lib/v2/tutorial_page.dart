import 'package:flutter/material.dart';

import 'theme.dart';

/// 新手教學（4 頁，內容同 v1 一致）：現行流程、示範數據誠實聲明、權限規則、到步流程。
const v2TutorialPages = <(String, String)>[
  ('點樣用', '輸入目的地 → 撳「出發」→ 開車。離目的地大約 1 km，App 會推介停車場（P）。第 1、2 次確認即刻轉線；第 3 次起要再撳「確認」或者辨識到「好」先轉。未確認可以撳「取消」，舊路線保持。'),
  ('數據同導航', '正常模式用即時數據同 Google 導航。設定入面開 DEMO 先用示範數據。示範卡會標明，唔當即時空位。導航提示跟手機嘅導航語言，App 自己嘅口播先係粵語。'),
  ('權限', '必要：精確位置（只喺行程期間用，唔背景追蹤）。可選：通知、藍牙（偵測熄匙）、咪（辨識可用先聽指令；冇就用畫面掣）。可以喺設定頁隨時改。'),
  ('到步', '藍牙熄匙而且喺目標附近，今日行程先出現「可能已泊入」。撳「確認已泊妥」之後先可以交反饋。手動結束唔會變成已泊妥。清單喺手機，完成當日香港時間午夜前先填得。'),
];

class TutorialPage extends StatefulWidget {
  const TutorialPage({super.key});

  @override
  State<TutorialPage> createState() => _TutorialPageState();
}

class _TutorialPageState extends State<TutorialPage> {
  final PageController _pages = PageController();
  int _index = 0;

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    Theme.of(context); // 主題切換時成頁跟住 rebuild
    final last = _index == v2TutorialPages.length - 1;
    return Scaffold(
      backgroundColor: V2.canvas,
      appBar: AppBar(title: Text('新手教學 ${_index + 1}/${v2TutorialPages.length}')),
      body: SafeArea(
        bottom: false,
        child: PageView(
          key: const Key('tutorial_pages'),
          controller: _pages,
          onPageChanged: (i) => setState(() => _index = i),
          children: [
            for (var i = 0; i < v2TutorialPages.length; i++)
              Padding(
                padding: const EdgeInsets.fromLTRB(24, 28, 24, 16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '第 ${i + 1} 步',
                      style: TextStyle(color: V2.signal, fontSize: 13.5, fontWeight: FontWeight.w800, letterSpacing: 0.4),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      v2TutorialPages[i].$1,
                      style: TextStyle(color: V2.text, fontSize: 30, fontWeight: FontWeight.w800, height: 1.2, letterSpacing: -0.4),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      v2TutorialPages[i].$2,
                      style: TextStyle(color: V2.textSecondary, fontSize: 16.5, height: 1.68),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 8, 24, 18),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (var i = 0; i < v2TutorialPages.length; i++)
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 180),
                      curve: Curves.easeOut,
                      width: i == _index ? 28 : 8,
                      height: 8,
                      margin: const EdgeInsets.symmetric(horizontal: 3),
                      decoration: BoxDecoration(
                        color: i == _index ? V2.signal : V2.panelHigh,
                        borderRadius: BorderRadius.circular(4),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 18),
              SizedBox(
                width: double.infinity,
                height: 54,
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
