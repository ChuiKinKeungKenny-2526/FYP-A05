import 'dart:async';

import 'package:flutter/foundation.dart';

import '../platform/overlay_channel.dart';

/// Flutter 端熱詞長聽 UI 狀態（由 `com.hkparking.copilot/overlay` channel 推送）。
/// - 未出發聽到「泊車助手」：`phase == COMMAND_LISTENING` → 聚焦終點欄＋提示「聽緊…去邊度？」。
/// - 系統辨識完 → `onHotwordCommand{kind: destination, text}` → 填入終點欄（唔自動出發）。
/// - 設定頁顯示模型首次下載進度／重試。
class HotwordUiState extends ChangeNotifier {
  HotwordUiState._();

  static final HotwordUiState instance = HotwordUiState._();

  bool _attached = false;
  String phase = 'IDLE';
  String model = 'UNKNOWN';
  double progress = 0;
  String? error;
  String? lastVoiceError;
  bool micGranted = true;
  bool prefEnabled = true;
  int destinationSeq = 0;
  String? destinationText;

  bool get isCommandListening => phase == 'COMMAND_LISTENING';
  bool get isHotwordListening => phase == 'HOTWORD_LISTENING';
  bool get modelDownloading => model == 'DOWNLOADING';
  bool get modelReady => model == 'READY';

  void attach() {
    if (_attached) return;
    _attached = true;
    OverlayChannel.hotwordStatusListeners.add(_onStatus);
    OverlayChannel.hotwordCommandListeners.add(_onCommand);
    OverlayChannel.hotwordErrorListeners.add(_onError);
    unawaited(refresh());
  }

  @visibleForTesting
  void detachForTest() {
    if (_attached) {
      OverlayChannel.hotwordStatusListeners.remove(_onStatus);
      OverlayChannel.hotwordCommandListeners.remove(_onCommand);
      OverlayChannel.hotwordErrorListeners.remove(_onError);
    }
    _attached = false;
    phase = 'IDLE';
    model = 'UNKNOWN';
    progress = 0;
    error = null;
    lastVoiceError = null;
    micGranted = true;
    prefEnabled = true;
    destinationText = null;
    destinationSeq = 0;
  }

  Future<void> refresh() async {
    try {
      applyStatus(await OverlayChannel.getHotwordStatus());
    } catch (_) {
      // MissingPluginException（測試／非 Android）：保持現狀。
    }
  }

  Future<void> retryModelDownload() async {
    try {
      await OverlayChannel.retryHotwordModelDownload();
    } catch (_) {}
    await refresh();
  }

  @visibleForTesting
  void applyCommandForTest(String kind, String text) => _onCommand(kind, text);

  @visibleForTesting
  void applyStatus(Map<Object?, Object?> raw) {
    phase = (raw['phase'] as String? ?? phase).toUpperCase();
    model = (raw['model'] as String? ?? model).toUpperCase();
    final p = raw['progress'];
    if (p is num) progress = p.toDouble().clamp(0, 1);
    error = raw['error'] as String?;
    micGranted = raw['micGranted'] != false;
    prefEnabled = raw['prefEnabled'] != false;
    notifyListeners();
  }

  void _onStatus(Map<Object?, Object?> raw) => applyStatus(raw);

  void _onCommand(String kind, String text) {
    if (kind != 'destination') return;
    final cleaned = text.trim();
    if (cleaned.isEmpty) return;
    destinationText = cleaned;
    destinationSeq += 1;
    notifyListeners();
  }

  void _onError(String code) {
    lastVoiceError = code;
    notifyListeners();
  }
}
