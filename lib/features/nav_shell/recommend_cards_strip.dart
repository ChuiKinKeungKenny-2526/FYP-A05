import 'package:copilot/core/constants/app_colors.dart';
import 'package:copilot/core/net/recommendation_card.dart';
import 'package:flutter/material.dart';

/// Google Maps place-card 風格：圓角 20 浮卡、pill 掣；第 3 次換場只改原本嗰張卡做「確認／取消」。
class RecommendCardsStrip extends StatelessWidget {
  const RecommendCardsStrip({
    super.key,
    required this.cards,
    required this.onConfirm,
    this.pendingCarparkId,
    this.onAcceptPending,
    this.onRejectPending,
  });

  final List<RecommendationCard> cards;
  final ValueChanged<int> onConfirm;

  /// 第 3 次起等同意嗰間。確認／取消放喺原本嗰張卡，唔另開一張卡。
  final String? pendingCarparkId;
  final VoidCallback? onAcceptPending;
  final VoidCallback? onRejectPending;

  @override
  Widget build(BuildContext context) {
    if (cards.isEmpty) return const SizedBox.shrink();
    return SizedBox(
      height: 204,
      child: ListView.separated(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        scrollDirection: Axis.horizontal,
        itemCount: cards.length,
        separatorBuilder: (_, _) => const SizedBox(width: 10),
        itemBuilder: (context, index) {
          final card = cards[index];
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
                      _ =>
                        staleMeter || card.vacancies < 0 ? '咪錶空位未確認，唔保證有位' : '空位 ${card.vacancies}',
                    };
          return Material(
            key: Key('recommend_card_$index'),
            color: AppColors.surfaceContainer,
            elevation: 4,
            shadowColor: Colors.black,
            borderRadius: BorderRadius.circular(AppColors.radiusCard),
            clipBehavior: Clip.antiAlias,
            child: Container(
              width: 248,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(AppColors.radiusCard),
                border: Border.all(color: AppColors.outlineVariant, width: 1),
              ),
              padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    card.name.isEmpty ? card.carparkId : card.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: AppColors.textPrimary, fontSize: 16, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                    decoration: BoxDecoration(
                      color: AppColors.surfaceContainerHigh,
                      borderRadius: BorderRadius.circular(AppColors.radiusPill),
                    ),
                    child: Text(
                      vacancy,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: AppColors.textSecondary, fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    ['${card.distanceMeters} m', if (card.isFallback) '咪錶後備'].join('・'),
                    style: const TextStyle(color: AppColors.textSecondary, fontSize: 13),
                  ),
                  Text(
                    card.feeSummary,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: AppColors.textSecondary, fontSize: 13),
                  ),
                  if (card.isStale || card.legacyContract)
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(
                        [if (card.isStale) '資料未更新', if (card.legacyContract) '舊版伺服器'].join('・'),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: AppColors.alertBreathing, fontSize: 12, fontWeight: FontWeight.w600),
                      ),
                    ),
                  const Spacer(),
                  SizedBox(
                    height: 40,
                    width: double.infinity,
                    child: card.carparkId == pendingCarparkId
                        ? Row(
                            children: [
                              Expanded(
                                child: FilledButton(
                                  key: const Key('switch_consent_confirm'),
                                  style: _filledCardButton,
                                  onPressed: onAcceptPending,
                                  child: const FittedBox(fit: BoxFit.scaleDown, child: Text('確認')),
                                ),
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: OutlinedButton(
                                  key: const Key('switch_consent_cancel'),
                                  style: _outlinedCardButton,
                                  onPressed: onRejectPending,
                                  child: const FittedBox(fit: BoxFit.scaleDown, child: Text('取消')),
                                ),
                              ),
                            ],
                          )
                        : FilledButton(
                            key: Key('confirm_card_$index'),
                            style: _filledCardButton,
                            onPressed: card.commitAllowed ? () => onConfirm(index) : null,
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                card.demonstrationSupply
                                    ? '示範數據，唔可以預留'
                                    : card.commitAllowed
                                        ? '確認去呢個'
                                        : card.availability == CardAvailability.unconfirmed
                                            ? '空位未確認，唔可以預留'
                                            : '只供參考，唔可以預留',
                              ),
                            ),
                          ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

final ButtonStyle _filledCardButton = FilledButton.styleFrom(
  minimumSize: const Size(0, 40),
  padding: const EdgeInsets.symmetric(horizontal: 12),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700),
);

final ButtonStyle _outlinedCardButton = OutlinedButton.styleFrom(
  minimumSize: const Size(0, 40),
  padding: const EdgeInsets.symmetric(horizontal: 12),
  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
  shape: const StadiumBorder(),
  textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700),
);
