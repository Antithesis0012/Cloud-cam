import 'dart:convert';

import 'aws_config.dart';

/// Amplify client config for a Cognito *User Pool only* (no Identity Pool,
/// no Amplify cloud service). Values come from the generated [AwsConfig].
String amplifyConfigJson() => jsonEncode({
      'UserAgent': 'aws-amplify-cli/2.0',
      'Version': '1.0',
      'auth': {
        'plugins': {
          'awsCognitoAuthPlugin': {
            'UserAgent': 'aws-amplify-cli/0.1.0',
            'Version': '0.1.0',
            'IdentityManager': {'Default': {}},
            'CognitoUserPool': {
              'Default': {
                'PoolId': AwsConfig.userPoolId,
                'AppClientId': AwsConfig.userPoolClientId,
                'Region': AwsConfig.region,
              },
            },
            'Auth': {
              'Default': {
                'authenticationFlowType': 'USER_SRP_AUTH',
                'usernameAttributes': ['EMAIL'],
                'signupAttributes': ['EMAIL'],
                'verificationMechanisms': ['EMAIL'],
                'passwordProtectionSettings': {
                  'passwordPolicyMinLength': 8,
                  'passwordPolicyCharacters': [
                    'REQUIRES_LOWERCASE',
                    'REQUIRES_UPPERCASE',
                    'REQUIRES_NUMBERS',
                  ],
                },
              },
            },
          },
        },
      },
    });
