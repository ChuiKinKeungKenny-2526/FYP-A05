import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/demo/demo_scenario_service.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:flutter/material.dart';

import 'theme.dart';

/// 推薦卡單行標籤顯示預算（預設最多 3 粒，其餘摺疊至 `+N`）。
class TagDisplayBudget {
  const TagDisplayBudget({required this.visible, required this.overflow});

  final List<DemoTag> visible;
  final List<DemoTag> overflow;

  int get overflowCount => overflow.length;
  bool get hasOverflow => overflow.isNotEmpty;
}

int _tagTierRank(int tier) => switch (tier) {
  1 => 0, // Tier 1 紅：即時警告（最高）
  3 => 1, // Tier 3 綠：泊車優惠／正向
  _ => 2, // Tier 2 黃：物理特徵
};

/// 3-Slot 標籤排序與截斷純函式：
/// 優先搶位順序為 **Tier 1 紅（最多 1 粒）＞ Tier 3 綠（最多 1 粒）＞ Tier 2 黃（最多 1 粒）**；
/// 若某優先層為空則依同順序遞補至最多 [maxVisible] 粒，剩餘放入 [TagDisplayBudget.overflow]。
TagDisplayBudget selectDisplayTags(List<DemoTag> tags, {int maxVisible = 3}) {
  if (tags.isEmpty || maxVisible <= 0) {
    return TagDisplayBudget(visible: const <DemoTag>[], overflow: List<DemoTag>.unmodifiable(tags));
  }
  final buckets = <int, List<DemoTag>>{
    1: <DemoTag>[],
    3: <DemoTag>[],
    2: <DemoTag>[],
  };
  for (final tag in tags) {
    final key = tag.tier == 1 ? 1 : (tag.tier == 2 ? 2 : 3);
    buckets[key]!.add(tag);
  }
  const priorityOrder = <int>[1, 3, 2];
  final picked = <DemoTag>[];
  final consumed = <int, int>{1: 0, 3: 0, 2: 0};

  // Pass 1：每層最多搶 1 粒（1 紅 ＞ 3 綠 ＞ 2 黃）
  for (final tier in priorityOrder) {
    if (picked.length >= maxVisible) break;
    final list = buckets[tier]!;
    if (list.isNotEmpty) {
      picked.add(list.first);
      consumed[tier] = 1;
    }
  }
  // Pass 2：仍有空位就按同一優先順序遞補
  if (picked.length < maxVisible) {
    for (final tier in priorityOrder) {
      final list = buckets[tier]!;
      var idx = consumed[tier]!;
      while (picked.length < maxVisible && idx < list.length) {
        picked.add(list[idx]);
        idx += 1;
      }
      consumed[tier] = idx;
    }
  }
  // 穩定排序，確保顯示順序永遠係紅 ＞ 綠 ＞ 黃
  final indexed = [for (var i = 0; i < picked.length; i++) (i, picked[i])];
  indexed.sort((a, b) {
    final rankCmp = _tagTierRank(a.$2.tier).compareTo(_tagTierRank(b.$2.tier));
    return rankCmp != 0 ? rankCmp : a.$1.compareTo(b.$1);
  });
  final visible = [for (final item in indexed) item.$2];

  final overflow = <DemoTag>[];
  for (final tier in priorityOrder) {
    final list = buckets[tier]!;
    final start = consumed[tier]!;
    if (start < list.length) overflow.addAll(list.sublist(start));
  }
  return TagDisplayBudget(
    visible: List<DemoTag>.unmodifiable(visible),
    overflow: List<DemoTag>.unmodifiable(overflow),
  );
}

Color _tagDotColor(int tier) => switch (tier) {
  1 => V2Palette.dark.vacancyLow,
  2 => V2Palette.dark.vacancyTight,
  _ => V2Palette.dark.vacancyGo,
};

const Color _tagChipBg = Color(0xFF1F262E);
const Color _tagChipBorder = Color(0xFF35404B);
const Color _tagMoreBg = Color(0xFF2B343E);
const TextStyle _tagLabelStyle = TextStyle(
  color: Color(0xFFFFFFFF),
  fontSize: 12,
  fontWeight: FontWeight.w700,
  height: 1.2,
);

/// 行程中「附近停車場」牌堆：一次顯示一張、左右掃、頁點；第 3 次換場只改原本嗰張卡做「確認／取消」。
class ParkingDeck extends StatefulWidget {
  const ParkingDeck({
    super.key,
    required this.cards,
    required this.onConfirm,
    required this.onDismiss,
    this.pendingCarparkId,
    this.onAcceptPending,
    this.onRejectPending,
    this.tagDemoEnabled,
    this.demoScenario,
    this.primaryCardCount,
    this.allTightBackupOnly = false,
    this.activeIndex,
  });

  final List<RecommendationCard> cards;
  final ValueChanged<int> onConfirm;
  final VoidCallback onDismiss;
  final String? pendingCarparkId;
  final VoidCallback? onAcceptPending;
  final VoidCallback? onRejectPending;
  final bool? tagDemoEnabled;
  final DemoScenario? demoScenario;
  final int? primaryCardCount;
  final bool allTightBackupOnly;
  final int? activeIndex;

  @override
  State<ParkingDeck> createState() => _ParkingDeckState();
}

class _ParkingDeckState extends State<ParkingDeck> {
  late final PageController _pages;
  late int _index;

  int _clampedIndex(int? raw) {
    if (widget.cards.isEmpty) return 0;
    return (raw ?? 0).clamp(0, widget.cards.length - 1);
  }

  @override
  void initState() {
    super.initState();
    _index = _clampedIndex(widget.activeIndex);
    _pages = PageController(initialPage: _index);
  }

  @override
  void didUpdateWidget(covariant ParkingDeck oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_index >= widget.cards.length) {
      _index = 0;
      if (_pages.hasClients) _pages.jumpToPage(0);
    } else if (widget.activeIndex != oldWidget.activeIndex && widget.activeIndex != null) {
      final next = _clampedIndex(widget.activeIndex);
      if (next != _index) {
        _index = next;
        if (_pages.hasClients) _pages.jumpToPage(next);
      }
    }
  }

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.cards.isEmpty) return const SizedBox.shrink();
    final showTagDemo = TripRuntime.instance.demoAllowed && (widget.tagDemoEnabled ?? TripRuntime.instance.tagDemoEnabled);
    final scenario = showTagDemo
        ? (widget.demoScenario ?? TripRuntime.instance.effectiveDemoScenario ?? DemoScenario.builtinFallback())
        : null;
    final perCardTags = [
      for (var i = 0; i < widget.cards.length; i++)
        scenario?.tagsForCard(carparkId: widget.cards[i].carparkId, index: i) ?? const <DemoTag>[],
    ];
    final hasDemoTags = perCardTags.any((tags) => tags.isNotEmpty);
    final hasStaleOrLegacy = widget.cards.any((c) => c.isStale || c.legacyContract);
    final scaler = MediaQuery.textScalerOf(context);
    final extra = (scaler.scale(14) - 14).clamp(0.0, 16.0);
    final tagRowHeight = 26.0 + (scaler.scale(12) - 12).clamp(0.0, 10.0);
    // 矮身版：距離同收費併一行、標籤單行高度隨字級彈性調整（基準 26px + 4px 頂距）。
    final cardHeight = 136.0 +
        (hasStaleOrLegacy ? (19.0 + extra * 1.2) : 0.0) +
        (hasDemoTags ? (tagRowHeight + 4.0) : 0.0) +
        extra * 4.2;
    return Material(
      color: V2.panel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(V2.rPanel),
        side: BorderSide(color: V2.hairline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Icon(Icons.garage_rounded, size: 18, color: V2.textSecondary),
                const SizedBox(width: 8),
                Text(
                  '附近停車場',
                  style: TextStyle(color: V2.textSecondary, fontSize: 13.5, fontWeight: FontWeight.w700, letterSpacing: 0.3),
                ),
                const Spacer(),
                Text(
                  '${_index + 1}/${widget.cards.length}',
                  style: TextStyle(color: V2.textMuted, fontSize: 12.5, fontWeight: FontWeight.w700),
                ),
                const SizedBox(width: 2),
                SizedBox(
                  width: 44,
                  height: 44,
                  child: IconButton(
                    key: const Key('deck_close'),
                    tooltip: '收埋',
                    padding: EdgeInsets.zero,
                    iconSize: 20,
                    icon: Icon(Icons.close_rounded, color: V2.textSecondary),
                    onPressed: widget.onDismiss,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 2),
            if (widget.allTightBackupOnly) ...[
              Container(
                key: const Key('deck_tight_backup_notice'),
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: V2.noticePanel,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: V2.notice.withValues(alpha: 0.45), width: 1),
                ),
                child: Text(
                  '附近空位偏緊 · 以下為後備參考',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: V2.notice, fontSize: 12, fontWeight: FontWeight.w700),
                ),
              ),
              const SizedBox(height: 6),
            ],
            SizedBox(
              height: cardHeight,
              child: PageView.builder(
                controller: _pages,
                itemCount: widget.cards.length,
                onPageChanged: (i) => setState(() => _index = i),
                itemBuilder: (context, index) {
                  final card = widget.cards[index];
                  final isBackup = card.isBackup ||
                      (widget.primaryCardCount != null && index >= widget.primaryCardCount!);
                  return _ParkingCard(
                    index: index,
                    card: card,
                    isBackup: isBackup,
                    demoTags: perCardTags[index],
                    tagRowHeight: tagRowHeight,
                    pending: card.carparkId == widget.pendingCarparkId,
                    onConfirm: () => widget.onConfirm(index),
                    onAcceptPending: widget.onAcceptPending,
                    onRejectPending: widget.onRejectPending,
                  );
                },
              ),
            ),
            if (widget.cards.length > 1) ...[
              const SizedBox(height: 8),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (var i = 0; i < widget.cards.length; i++)
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 180),
                      curve: Curves.easeOut,
                      width: i == _index ? 20 : 6,
                      height: 6,
                      margin: const EdgeInsets.symmetric(horizontal: 3),
                      decoration: BoxDecoration(
                        color: i == _index ? V2.signal : V2.hairline,
                        borderRadius: BorderRadius.circular(3),
                      ),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _ParkingCard extends StatelessWidget {
  const _ParkingCard({
    required this.index,
    required this.card,
    required this.isBackup,
    required this.demoTags,
    required this.tagRowHeight,
    required this.pending,
    required this.onConfirm,
    this.onAcceptPending,
    this.onRejectPending,
  });

  final int index;
  final RecommendationCard card;
  final bool isBackup;
  final List<DemoTag> demoTags;
  final double tagRowHeight;
  final bool pending;
  final VoidCallback onConfirm;
  final VoidCallback? onAcceptPending;
  final VoidCallback? onRejectPending;

  @override
  Widget build(BuildContext context) {
    final staleMeter = card.type == 'METER' && card.isStale;
    final staleKnown = card.isStale && card.type != 'METER' && card.vacancies >= 0;
    final vacancy = card.demonstrationSupply
        ? '示範數據，唔係即時供應'
        : card.vacancyUnknown
            ? '空位未知'
            : staleKnown
                ? '最後已知空位 ${card.vacancies}（未更新，唔保證）'
                : switch (card.availability) {
                    CardAvailability.noAvailability => '暫時冇位（只供參考）',
                    CardAvailability.lastKnownZero => '最後已知冇位（而家未知）',
                    CardAvailability.unconfirmed when card.type != 'METER' => '空位未確認，唔保證有位',
                    _ => staleMeter || card.vacancies < 0 ? '咪錶空位未確認，唔保證有位' : '空位 ${card.vacancies}',
                  };
    final ctaLabel = card.demonstrationSupply
        ? '示範數據，唔可以預留'
        : card.commitAllowed
            ? '確認去呢個'
            : card.availability == CardAvailability.unconfirmed
                ? '空位未確認，唔可以預留'
                : '只供參考，唔可以預留';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                card.name.isEmpty ? card.carparkId : card.name,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: V2.text, fontSize: 20, fontWeight: FontWeight.w800, letterSpacing: -0.1, height: 1.25),
              ),
            ),
            if (isBackup) ...[
              const SizedBox(width: 8),
              Container(
                key: Key('card_backup_badge_$index'),
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: V2.noticePanel,
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(color: V2.notice.withValues(alpha: 0.55), width: 1),
                ),
                child: Text(
                  '後備',
                  style: TextStyle(color: V2.notice, fontSize: 10.5, fontWeight: FontWeight.w800, height: 1.2),
                ),
              ),
            ],
          ],
        ),
        const SizedBox(height: 6),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
          decoration: BoxDecoration(
            color: V2.panelRaised,
            borderRadius: BorderRadius.circular(999),
          ),
          child: Text(
            vacancy,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(color: V2.textSecondary, fontSize: 12.5, fontWeight: FontWeight.w600),
          ),
        ),
        const SizedBox(height: 6),
        // 距離（粗）＋收費（次）同一行：慳高度，字級不變。
        Row(
          crossAxisAlignment: CrossAxisAlignment.baseline,
          textBaseline: TextBaseline.alphabetic,
          children: [
            Text(
              ['${card.distanceMeters} m', if (card.isFallback) '咪錶後備'].join('・'),
              style: TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w800),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                card.feeSummary,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: V2.textSecondary, fontSize: 13.5),
              ),
            ),
          ],
        ),
        if (card.isStale || card.legacyContract)
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Text(
              [if (card.isStale) '資料未更新', if (card.legacyContract) '舊版伺服器'].join('・'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: V2.notice, fontSize: 12.5, fontWeight: FontWeight.w700),
            ),
          ),
        if (demoTags.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            // 3-Slot 單行高度隨字級彈性調整（基準 26px，上限 +10px），超過 3 粒尾端補 +N。
            child: SizedBox(
              height: tagRowHeight,
              child: Builder(
                builder: (context) {
                  final budget = selectDisplayTags(demoTags, maxVisible: 3);
                  final allOrdered = [...budget.visible, ...budget.overflow];
                  return Row(
                    children: [
                      Flexible(
                        child: SingleChildScrollView(
                          scrollDirection: Axis.horizontal,
                          child: Row(
                            key: Key('demo_tags_wrap_$index'),
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Container(
                                key: Key('demo_tags_badge_$index'),
                                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                                decoration: BoxDecoration(
                                  color: V2.signal,
                                  borderRadius: BorderRadius.circular(999),
                                ),
                                child: Text(
                                  '示範',
                                  style: TextStyle(
                                    color: V2.onSignal,
                                    fontSize: 10.5,
                                    fontWeight: FontWeight.w800,
                                    height: 1.2,
                                  ),
                                ),
                              ),
                              for (final tag in budget.visible)
                                Padding(
                                  padding: const EdgeInsets.only(left: 6),
                                  child: _DemoTagChip(cardIndex: index, tag: tag),
                                ),
                            ],
                          ),
                        ),
                      ),
                      if (budget.hasOverflow)
                        Padding(
                          padding: const EdgeInsets.only(left: 6),
                          child: _MoreTagsChip(
                            cardIndex: index,
                            overflowCount: budget.overflowCount,
                            onInspect: () => _showAllTagsSheet(context, card, allOrdered),
                          ),
                        ),
                    ],
                  );
                },
              ),
            ),
          ),
        const Spacer(),
        SizedBox(
          height: 48,
          width: double.infinity,
          child: pending
              ? Row(
                  children: [
                    Expanded(
                      child: FilledButton(
                        key: const Key('switch_consent_confirm'),
                        style: _cardButtonStyle,
                        onPressed: onAcceptPending,
                        child: const FittedBox(fit: BoxFit.scaleDown, child: Text('確認')),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: OutlinedButton(
                        key: const Key('switch_consent_cancel'),
                        style: _cardOutlineStyle,
                        onPressed: onRejectPending,
                        child: const FittedBox(fit: BoxFit.scaleDown, child: Text('取消')),
                      ),
                    ),
                  ],
                )
              : FilledButton(
                  key: Key('confirm_card_$index'),
                  style: _cardButtonStyle,
                  onPressed: card.commitAllowed ? onConfirm : null,
                  child: FittedBox(fit: BoxFit.scaleDown, child: Text(ctaLabel)),
                ),
        ),
      ],
    );
  }
}

final ButtonStyle _cardButtonStyle = FilledButton.styleFrom(
  minimumSize: const Size(0, 48),
  padding: const EdgeInsets.symmetric(horizontal: 16),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
);

final ButtonStyle _cardOutlineStyle = OutlinedButton.styleFrom(
  minimumSize: const Size(0, 48),
  padding: const EdgeInsets.symmetric(horizontal: 16),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
);

class _DemoTagChip extends StatelessWidget {
  const _DemoTagChip({required this.cardIndex, required this.tag});

  final int cardIndex;
  final DemoTag tag;

  @override
  Widget build(BuildContext context) {
    final dotColor = _tagDotColor(tag.tier);
    return Tooltip(
      message: tag.detail,
      child: Container(
        key: Key('demo_tag_${cardIndex}_${tag.tier}_${tag.code}'),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: _tagChipBg,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: _tagChipBorder, width: 1),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              key: Key('demo_tag_dot_${cardIndex}_${tag.tier}_${tag.code}'),
              width: 7,
              height: 7,
              decoration: BoxDecoration(color: dotColor, shape: BoxShape.circle),
            ),
            const SizedBox(width: 5),
            Text(
              tag.label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: _tagLabelStyle,
            ),
          ],
        ),
      ),
    );
  }
}

class _MoreTagsChip extends StatelessWidget {
  const _MoreTagsChip({
    required this.cardIndex,
    required this.overflowCount,
    required this.onInspect,
  });

  final int cardIndex;
  final int overflowCount;
  final VoidCallback onInspect;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: '檢視全部標籤（尚有 $overflowCount 項）',
      child: Material(
        color: _tagMoreBg,
        shape: StadiumBorder(side: BorderSide(color: _tagChipBorder, width: 1)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          key: Key('demo_tags_more_$cardIndex'),
          onTap: onInspect,
          onLongPress: onInspect,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
            child: Text(
              '+$overflowCount',
              maxLines: 1,
              style: _tagLabelStyle,
            ),
          ),
        ),
      ),
    );
  }
}

void _showAllTagsSheet(BuildContext context, RecommendationCard card, List<DemoTag> tags) {
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    backgroundColor: V2.panel,
    builder: (sheetContext) {
      final maxHeight = MediaQuery.sizeOf(sheetContext).height * 0.72;
      return SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: maxHeight),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
            child: Column(
              key: const Key('demo_tags_detail_sheet'),
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  card.name.isEmpty ? card.carparkId : card.name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: V2.text, fontSize: 17, fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: 12),
                Flexible(
                  child: ListView.separated(
                    shrinkWrap: true,
                    itemCount: tags.length,
                    separatorBuilder: (_, _) => const SizedBox(height: 10),
                    itemBuilder: (_, i) {
                      final tag = tags[i];
                      return Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: V2.panelRaised,
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(color: V2.hairline, width: 1),
                        ),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Padding(
                              padding: const EdgeInsets.only(top: 5),
                              child: Container(
                                width: 8,
                                height: 8,
                                decoration: BoxDecoration(
                                  color: _tagDotColor(tag.tier),
                                  shape: BoxShape.circle,
                                ),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    tag.label,
                                    style: TextStyle(
                                      color: V2.text,
                                      fontSize: 14,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    tag.detail,
                                    style: TextStyle(
                                      color: V2.textSecondary,
                                      fontSize: 12.5,
                                      height: 1.35,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      );
    },
  );
}
