import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/features/trip_history/feedback_fixture_app.dart';
import 'package:copilot/v2/cockpit_screen.dart';
import 'package:copilot/v2/theme.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

Future<void> main(List<String> args) async {
  WidgetsFlutterBinding.ensureInitialized();
  if (kDebugMode && args.contains(feedbackFixtureArg)) {
    runApp(const FeedbackFixtureApp());
    return;
  }
  OverlayChannel.attach();
  Object? attachError;
  try {
    await TripRuntime.instance.attach();
  } catch (error) {
    attachError = error;
  }
  runApp(CopilotApp(attachError: attachError));
}

class CopilotApp extends StatefulWidget {
  const CopilotApp({super.key, this.attachError});

  final Object? attachError;

  @override
  State<CopilotApp> createState() => _CopilotAppState();
}

class _CopilotAppState extends State<CopilotApp> {
  Object? _error;

  @override
  void initState() {
    super.initState();
    _error = widget.attachError;
  }

  Future<void> _retry() async {
    try {
      await TripRuntime.instance.attach();
      if (mounted) setState(() => _error = null);
    } catch (error) {
      if (mounted) setState(() => _error = error);
    }
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: V2.appTitle,
      debugShowCheckedModeBanner: false,
      theme: buildV2Theme(),
      home: _error == null ? const CockpitScreen() : _AttachErrorScreen(error: _error!, onRetry: _retry),
    );
  }
}

class _AttachErrorScreen extends StatelessWidget {
  const _AttachErrorScreen({required this.error, required this.onRetry});

  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: V2.canvas,
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(32),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 84,
                  height: 84,
                  decoration: const BoxDecoration(color: V2.panel, shape: BoxShape.circle),
                  child: const Icon(Icons.wifi_off_rounded, color: V2.signal, size: 34),
                ),
                const SizedBox(height: 22),
                const Text('未能連接行程', style: TextStyle(color: V2.text, fontSize: 23, fontWeight: FontWeight.w800)),
                const SizedBox(height: 8),
                Text('$error', textAlign: TextAlign.center, style: const TextStyle(color: V2.textMuted, fontSize: 13, height: 1.45)),
                const SizedBox(height: 26),
                FilledButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh_rounded, size: 20), label: const Text('重試')),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
