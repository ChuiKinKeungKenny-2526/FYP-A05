import 'package:copilot/core/net/recommendation_card.dart';
import 'package:flutter/material.dart';

import 'theme.dart';
import 'widgets.dart';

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
  });

  final List<RecommendationCard> cards;
  final ValueChanged<int> onConfirm;
  final VoidCallback onDismiss;
  final String? pendingCarparkId;
  final VoidCallback? onAcceptPending;
  final VoidCallback? onRejectPending;

  @override
  State<ParkingDeck> createState() => _ParkingDeckState();
}

class _ParkingDeckState extends State<ParkingDeck> {
  final PageController _pages = PageController();
  int _index = 0;

  @override
  void didUpdateWidget(covariant ParkingDeck oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_index >= widget.cards.length) {
      _index = 0;
      if (_pages.hasClients) _pages.jumpToPage(0);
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
    final scaler = MediaQuery.textScalerOf(context);
    final extra = (scaler.scale(14) - 14).clamp(0.0, 16.0);
    final cardHeight = 214 + extra * 1.8;
    return Material(
      color: V2.panel,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(V2.rPanel),
        side: const BorderSide(color: V2.hairline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.garage_rounded, size: 18, color: V2.textSecondary),
                const SizedBox(width: 8),
                const Text(
                  '附近停車場',
                  style: TextStyle(color: V2.textSecondary, fontSize: 13.5, fontWeight: FontWeight.w700, letterSpacing: 0.3),
                ),
                const Spacer(),
                Text(
                  '${_index + 1}/${widget.cards.length}',
                  style: const TextStyle(color: V2.textMuted, fontSize: 12.5, fontWeight: FontWeight.w700),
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
                    icon: const Icon(Icons.close_rounded, color: V2.textSecondary),
                    onPressed: widget.onDismiss,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            SizedBox(
              height: cardHeight,
              child: PageView.builder(
                controller: _pages,
                itemCount: widget.cards.length,
                onPageChanged: (i) => setState(() => _index = i),
                itemBuilder: (context, index) {
                  final card = widget.cards[index];
                  return _ParkingCard(
                    index: index,
                    card: card,
                    pending: card.carparkId == widget.pendingCarparkId,
                    onConfirm: () => widget.onConfirm(index),
                    onAcceptPending: widget.onAcceptPending,
                    onRejectPending: widget.onRejectPending,
                  );
                },
              ),
            ),
            if (widget.cards.length > 1) ...[
              const SizedBox(height: 12),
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
    required this.pending,
    required this.onConfirm,
    this.onAcceptPending,
    this.onRejectPending,
  });

  final int index;
  final RecommendationCard card;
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
        Text(
          card.name.isEmpty ? card.carparkId : card.name,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(color: V2.text, fontSize: 20, fontWeight: FontWeight.w800, letterSpacing: -0.1, height: 1.25),
        ),
        const SizedBox(height: 8),
        V2Pill(label: vacancy, foreground: V2.textSecondary, background: V2.panelRaised),
        const SizedBox(height: 10),
        Text(
          ['${card.distanceMeters} m', if (card.isFallback) '咪錶後備'].join('・'),
          style: const TextStyle(color: V2.text, fontSize: 16, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: 1),
        Text(
          card.feeSummary,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(color: V2.textSecondary, fontSize: 13.5),
        ),
        if (card.isStale || card.legacyContract)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              [if (card.isStale) '資料未更新', if (card.legacyContract) '舊版伺服器'].join('・'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: V2.notice, fontSize: 12.5, fontWeight: FontWeight.w700),
            ),
          ),
        const Spacer(),
        SizedBox(
          height: 50,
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
  minimumSize: const Size(0, 50),
  padding: const EdgeInsets.symmetric(horizontal: 16),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
);

final ButtonStyle _cardOutlineStyle = OutlinedButton.styleFrom(
  minimumSize: const Size(0, 50),
  padding: const EdgeInsets.symmetric(horizontal: 16),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
);
