import 'package:emergency_cloud_cam/config/amplify_config.dart';
import 'package:flutter_test/flutter_test.dart';
import 'dart:convert';

void main() {
  test('Amplify config targets a Cognito user pool only', () {
    final cfg = jsonDecode(amplifyConfigJson()) as Map<String, dynamic>;
    final plugin = cfg['auth']['plugins']['awsCognitoAuthPlugin'] as Map<String, dynamic>;
    expect(plugin['CognitoUserPool']['Default']['PoolId'], isNotEmpty);
    expect(plugin.containsKey('CredentialsProvider'), isFalse);
  });
}
