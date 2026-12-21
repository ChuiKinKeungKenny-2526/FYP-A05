import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/voice/hotword_ui_state.dart';
import 'package:copilot/features/nav_shell/destination_input_bar.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const codec = StandardMethodCodec();
  late List<String> calls;
  late Map<String, Object?> status;

  Future<void> emit(String method, Object? args) async {
    final data = codec.encodeMethodCall(MethodCall(method, args));
    await TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .handlePlatformMessage(OverlayChannel.name, data, (_) {});
    await Future<void>.delayed(Duration.zero);
  }

  setUp(() {
    HotwordUiState.instance.detachForTest();
    OverlayChannel.resetForTest();
    OverlayChannel.attach();
    calls = [];
    status = {
      'phase': 'IDLE',
      'model': 'MISSING',
      'progress': 0.0,
      'micGranted': true,
      'prefEnabled': true,
    };
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      OverlayChannel.channel,
      (call) async {
        calls.add(call.method);
        if (call.method == 'getHotwordStatus') return status;
        if (call.method == 'retryHotwordModelDownload') {
          status = {...status, 'model': 'DOWNLOADING', 'progress': 0.0};
          return null;
        }
        return null;
      },
    );
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(OverlayChannel.channel, null);
    HotwordUiState.instance.detachForTest();
    OverlayChannel.resetForTest();
  });

  test('refresh 讀原生狀態；channel 事件更新 phase／model／目的地／error', () async {
    status = {...status, 'phase': 'HOTWORD_LISTENING', 'model': 'DOWNLOADING', 'progress': 0.25};
    HotwordUiState.instance.attach();
    await HotwordUiState.instance.refresh();
    expect(calls, contains('getHotwordStatus'));
    expect(HotwordUiState.instance.isHotwordListening, isTrue);
    expect(HotwordUiState.instance.modelDownloading, isTrue);
    expect(HotwordUiState.instance.progress, closeTo(0.25, 0.0001));

    var notified = 0;
    void listener() => notified += 1;
    HotwordUiState.instance.addListener(listener);
    await emit('onHotwordStatus', {
      'phase': 'COMMAND_LISTENING',
      'model': 'READY',
      'progress': 1.0,
      'micGranted': true,
      'prefEnabled': true,
    });
    expect(HotwordUiState.instance.isCommandListening, isTrue);
    expect(HotwordUiState.instance.modelReady, isTrue);

    await emit('onHotwordCommand', {'kind': 'destination', 'text': '朗豪坊'});
    expect(HotwordUiState.instance.destinationText, '朗豪坊');
    expect(HotwordUiState.instance.destinationSeq, 1);

    await emit('onHotwordError', {'code': 'NO_PERMISSION'});
    expect(HotwordUiState.instance.lastVoiceError, 'NO_PERMISSION');
    expect(notified, greaterThanOrEqualTo(3));
    HotwordUiState.instance.removeListener(listener);
  });

  test('retryModelDownload 呼叫原生並重新讀狀態', () async {
    await HotwordUiState.instance.retryModelDownload();
    expect(calls, containsAll(<String>['retryHotwordModelDownload', 'getHotwordStatus']));
    expect(HotwordUiState.instance.modelDownloading, isTrue);
  });

  testWidgets('未出發熱詞：提示「聽緊…去邊度？」＋系統文字自動填終點欄，唔自動提交', (tester) async {
    String? submitted;
    HotwordUiState.instance.detachForTest();
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: DestinationInputBar(onSubmit: (raw) async => submitted = raw),
      ),
    ));
    await tester.pump();

    HotwordUiState.instance.applyStatus(const {'phase': 'COMMAND_LISTENING', 'model': 'READY'});
    await tester.pump();
    expect(find.byKey(const Key('hotword_hint')), findsOneWidget);
    expect(find.text('聽緊…去邊度？'), findsOneWidget);

    HotwordUiState.instance.applyCommandForTest('destination', '朗豪坊');
    await tester.pump();
    final field = tester.widget<TextField>(find.byKey(const Key('destination_field')));
    expect(field.controller!.text, '朗豪坊');
    expect(submitted, isNull, reason: '熱詞填欄後要用戶自己撳「去」');

    await tester.tap(find.byKey(const Key('destination_submit')));
    await tester.pump();
    expect(submitted, '朗豪坊');
  });
}
