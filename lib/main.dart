import 'package:copilot/app/trip_runtime.dart';
import 'package:copilot/core/constants/app_colors.dart';
import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/features/ignition/ignition_screen.dart';
import 'package:copilot/features/trip_history/feedback_fixture_app.dart';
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

const ColorScheme _darkScheme = ColorScheme.dark(
  primary: AppColors.amberSteady,
  onPrimary: AppColors.onAmber,
  primaryContainer: Color(0xFF4A3500),
  onPrimaryContainer: Color(0xFFFFDF9E),
  secondary: AppColors.textSecondary,
  onSecondary: Color(0xFF101214),
  secondaryContainer: AppColors.surfaceContainerHighest,
  onSecondaryContainer: AppColors.textPrimary,
  surface: AppColors.surface,
  onSurface: AppColors.textPrimary,
  onSurfaceVariant: AppColors.textSecondary,
  surfaceContainerLowest: AppColors.surface,
  surfaceContainerLow: AppColors.surfaceContainer,
  surfaceContainer: AppColors.surfaceContainer,
  surfaceContainerHigh: AppColors.surfaceContainerHigh,
  surfaceContainerHighest: AppColors.surfaceContainerHighest,
  outline: AppColors.outline,
  outlineVariant: AppColors.outlineVariant,
  error: AppColors.alertBreathing,
  onError: Color(0xFF1F0F00),
  surfaceTint: Colors.transparent,
);

const ButtonStyle _pillButton = ButtonStyle(
  minimumSize: WidgetStatePropertyAll(Size(64, 48)),
  padding: WidgetStatePropertyAll(EdgeInsets.symmetric(horizontal: 24)),
  shape: WidgetStatePropertyAll(StadiumBorder()),
  textStyle: WidgetStatePropertyAll(
    TextStyle(fontSize: 15, fontWeight: FontWeight.w700, letterSpacing: 0.1),
  ),
);

ThemeData buildAppTheme() {
  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: _darkScheme,
    scaffoldBackgroundColor: AppColors.surface,
    splashFactory: InkSparkle.splashFactory,
    textTheme: const TextTheme(
      headlineSmall: TextStyle(fontSize: 24, fontWeight: FontWeight.w700, color: AppColors.textPrimary, letterSpacing: -0.2),
      titleLarge: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: AppColors.textPrimary),
      titleMedium: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.textPrimary),
      bodyLarge: TextStyle(fontSize: 16, color: AppColors.textPrimary, height: 1.4),
      bodyMedium: TextStyle(fontSize: 14, color: AppColors.textSecondary, height: 1.4),
      bodySmall: TextStyle(fontSize: 12.5, color: AppColors.textTertiary, height: 1.35),
      labelLarge: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textPrimary),
    ),
    appBarTheme: const AppBarTheme(
      backgroundColor: AppColors.surface,
      foregroundColor: AppColors.textPrimary,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: AppColors.textPrimary),
      iconTheme: IconThemeData(color: AppColors.textPrimary),
    ),
    filledButtonTheme: FilledButtonThemeData(style: _pillButton),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: _pillButton.copyWith(
        foregroundColor: const WidgetStatePropertyAll(AppColors.textPrimary),
        side: const WidgetStatePropertyAll(BorderSide(color: AppColors.outline, width: 1.2)),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: ButtonStyle(
        shape: const WidgetStatePropertyAll(StadiumBorder()),
        textStyle: const WidgetStatePropertyAll(TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
        foregroundColor: const WidgetStatePropertyAll(AppColors.amberSteady),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: AppColors.navBarBackground,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      height: 72,
      indicatorColor: AppColors.amberSteady,
      indicatorShape: const StadiumBorder(),
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
      iconTheme: WidgetStateProperty.resolveWith(
        (states) => IconThemeData(
          size: 24,
          color: states.contains(WidgetState.selected) ? AppColors.onAmber : AppColors.textSecondary,
        ),
      ),
      labelTextStyle: WidgetStateProperty.resolveWith(
        (states) => TextStyle(
          fontSize: 12,
          fontWeight: states.contains(WidgetState.selected) ? FontWeight.w700 : FontWeight.w500,
          color: states.contains(WidgetState.selected) ? AppColors.textPrimary : AppColors.textTertiary,
        ),
      ),
    ),
    dividerTheme: const DividerThemeData(color: AppColors.outlineVariant, thickness: 1, space: 1),
    listTileTheme: const ListTileThemeData(
      textColor: AppColors.textPrimary,
      iconColor: AppColors.textSecondary,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(16))),
    ),
    radioTheme: RadioThemeData(
      fillColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? AppColors.amberSteady : AppColors.textTertiary,
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? AppColors.onAmber : AppColors.textTertiary,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? AppColors.amberSteady : AppColors.surfaceContainerHighest,
      ),
      trackOutlineColor: const WidgetStatePropertyAll(Colors.transparent),
    ),
    chipTheme: const ChipThemeData(
      backgroundColor: AppColors.surfaceContainerHigh,
      selectedColor: AppColors.amberSteady,
      disabledColor: AppColors.surfaceContainer,
      showCheckmark: false,
      shape: StadiumBorder(),
      side: BorderSide(color: AppColors.outline, width: 1),
      padding: EdgeInsets.symmetric(horizontal: 6, vertical: 4),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppColors.surfaceContainerHigh,
      hintStyle: const TextStyle(color: AppColors.textTertiary),
      counterStyle: const TextStyle(color: AppColors.textTertiary, fontSize: 11.5),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(AppColors.radiusControl), borderSide: BorderSide.none),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(AppColors.radiusControl), borderSide: BorderSide.none),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppColors.radiusControl),
        borderSide: const BorderSide(color: AppColors.amberSteady, width: 1.5),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: AppColors.surfaceContainerHigh,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(28)),
      titleTextStyle: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: AppColors.textPrimary),
      contentTextStyle: const TextStyle(fontSize: 14.5, color: AppColors.textSecondary, height: 1.5),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: AppColors.surfaceContainerHighest,
      contentTextStyle: const TextStyle(color: AppColors.textPrimary, fontSize: 14),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: AppColors.amberSteady),
  );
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
      title: '泊車副駕',
      debugShowCheckedModeBanner: false,
      theme: buildAppTheme(),
      home: _error == null
          ? const IgnitionScreen()
          : Scaffold(
              backgroundColor: AppColors.surface,
              body: SafeArea(
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.all(32),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 72,
                          height: 72,
                          decoration: const BoxDecoration(color: AppColors.surfaceContainerHigh, shape: BoxShape.circle),
                          child: const Icon(Icons.wifi_off_rounded, color: AppColors.amberSteady, size: 32),
                        ),
                        const SizedBox(height: 20),
                        const Text(
                          '未能連接行程',
                          style: TextStyle(color: AppColors.textPrimary, fontSize: 22, fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(height: 8),
                        Text(
                          '$_error',
                          textAlign: TextAlign.center,
                          style: const TextStyle(color: AppColors.textTertiary, fontSize: 13, height: 1.4),
                        ),
                        const SizedBox(height: 24),
                        FilledButton.icon(
                          onPressed: _retry,
                          icon: const Icon(Icons.refresh_rounded, size: 20),
                          label: const Text('重試'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
    );
  }
}
