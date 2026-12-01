import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:clerk_flutter/clerk_flutter.dart';
import 'package:just_audio_background/just_audio_background.dart';

import 'core/theme/app_theme.dart';
import 'core/auth/session_gate.dart'; // Fixed path to match 'core/theme/app_theme.dart'
import 'screens/dashboard_screen.dart';
import 'screens/auth/home_page.dart';

const clerkKey = String.fromEnvironment('CLERK_PUBLISHABLE_KEY');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  await JustAudioBackground.init(
    androidNotificationChannelId: 'com.example.scrolz.audio',
    androidNotificationChannelName: 'Scrolz audio',
    androidNotificationOngoing: true,
  );

  // Safely log key details without crashing if the key is fewer than 8 characters
  final keyPreview = clerkKey.isEmpty
      ? 'EMPTY'
      : clerkKey.length >= 12
          ? 'starts: ${clerkKey.substring(0, 8)}, ends: ${clerkKey.substring(clerkKey.length - 4)}'
          : 'too short to preview';
  debugPrint('Clerk key length: ${clerkKey.length} ($keyPreview)');

  if (clerkKey.isEmpty) {
    runApp(
      const MaterialApp(
        home: Scaffold(
          body: Center(
            child: Padding(
              padding: EdgeInsets.all(24),
              child: Text(
                'CLERK_PUBLISHABLE_KEY is missing.\nRun with --dart-define-from-file=env.json',
                textAlign: TextAlign.center,
              ),
            ),
          ),
        ),
      ),
    );
    return;
  }

  runApp(
    ClerkAuth(
      config: ClerkAuthConfig(publishableKey: clerkKey),
      child: const MyApp(),
    ),
  );
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Scrolz',
      theme: AppTheme.dark,
      debugShowCheckedModeBanner: false,
      home: ClerkErrorListener(
        child: ClerkAuthBuilder(
          signedInBuilder: (context, authState) =>
              const SessionGate(child: DashboardScreen()),
          signedOutBuilder: (context, authState) => const HomePage(),
        ),
      ),
    );
  }
}
