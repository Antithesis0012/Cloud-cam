import 'package:amplify_auth_cognito/amplify_auth_cognito.dart';
import 'package:amplify_authenticator/amplify_authenticator.dart';
import 'package:amplify_flutter/amplify_flutter.dart';
import 'package:flutter/material.dart';

import 'config/amplify_config.dart';
import 'screens/home_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    await Amplify.addPlugin(AmplifyAuthCognito());
    await Amplify.configure(amplifyConfigJson());
  } on AmplifyAlreadyConfiguredException {
    // hot restart
  }
  runApp(const EmergencyCloudCamApp());
}

class EmergencyCloudCamApp extends StatelessWidget {
  const EmergencyCloudCamApp({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = ColorScheme.fromSeed(seedColor: Colors.red);
    // Authenticator shows Cognito sign-up / verify-email / sign-in /
    // forgot-password screens until the user is signed in.
    return Authenticator(
      child: MaterialApp(
        title: 'Emergency Cloud Cam',
        theme: ThemeData(colorScheme: scheme, useMaterial3: true),
        darkTheme: ThemeData(
            colorScheme: ColorScheme.fromSeed(seedColor: Colors.red, brightness: Brightness.dark),
            useMaterial3: true),
        builder: Authenticator.builder(),
        home: const HomeScreen(),
      ),
    );
  }
}
