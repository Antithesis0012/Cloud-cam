import 'dart:convert';

import 'package:amplify_auth_cognito/amplify_auth_cognito.dart';
import 'package:amplify_flutter/amplify_flutter.dart';
import 'package:http/http.dart' as http;

import '../config/aws_config.dart';

class ApiException implements Exception {
  ApiException(this.statusCode, this.message);
  final int statusCode;
  final String message;
  @override
  String toString() => 'API $statusCode: $message';
}

/// Talks to the HTTP API. Every call sends the Cognito ID token, which the
/// API Gateway JWT authorizer checks. Amplify refreshes tokens automatically.
class ApiClient {
  ApiClient._();
  static final instance = ApiClient._();

  static const _timeout = Duration(seconds: 20);
  final _http = http.Client();

  Future<String> _idToken() async {
    final session = await Amplify.Auth.fetchAuthSession() as CognitoAuthSession;
    return session.userPoolTokensResult.value.idToken.raw;
  }

  Future<dynamic> _send(String method, String path, [Map<String, dynamic>? body]) async {
    final req = http.Request(method, Uri.parse('${AwsConfig.apiUrl}$path'))
      ..headers['Authorization'] = 'Bearer ${await _idToken()}'
      ..headers['Content-Type'] = 'application/json';
    if (body != null) req.body = jsonEncode(body);
    final res = await http.Response.fromStream(await _http.send(req).timeout(_timeout));
    final data = res.body.isEmpty ? null : jsonDecode(res.body);
    if (res.statusCode >= 400) {
      final msg = data is Map && data['error'] != null ? data['error'] as String : res.body;
      throw ApiException(res.statusCode, msg);
    }
    return data;
  }

  // ---- Sessions ----
  Future<String> startSession({double? lat, double? lng, double? accuracy}) async {
    final data = await _send('POST', '/sessions', {
      if (lat != null && lng != null) 'location': {'lat': lat, 'lng': lng, 'accuracy': ?accuracy},
    });
    return data['sessionId'] as String;
  }

  Future<Map<String, dynamic>> uploadUrl(String sessionId, int n) async =>
      await _send('POST', '/sessions/$sessionId/chunks/$n/url') as Map<String, dynamic>;

  /// Uploads chunk bytes straight to S3 with the presigned URL.
  Future<void> putChunk(Map<String, dynamic> target, List<int> bytes) async {
    final headers = Map<String, String>.from(target['headers'] as Map);
    final res = await _http
        .put(Uri.parse(target['url'] as String), headers: headers, body: bytes)
        .timeout(const Duration(seconds: 120));
    if (res.statusCode != 200) throw ApiException(res.statusCode, 'S3 upload failed');
  }

  Future<void> endSession(String sessionId, int totalChunks) =>
      _send('POST', '/sessions/$sessionId/end', {'totalChunks': totalChunks});

  Future<List<Map<String, dynamic>>> listSessions() async {
    final data = await _send('GET', '/sessions');
    return (data['sessions'] as List).cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> getSession(String id, {bool includeChunks = false}) async =>
      await _send('GET', '/sessions/$id${includeChunks ? '?includeChunks=true' : ''}')
          as Map<String, dynamic>;

  Future<void> deleteSession(String id) => _send('DELETE', '/sessions/$id');

  // ---- Contacts ----
  Future<List<Map<String, dynamic>>> listContacts() async {
    final data = await _send('GET', '/contacts');
    return (data['contacts'] as List).cast<Map<String, dynamic>>();
  }

  Future<void> addContact(String email, String name) =>
      _send('POST', '/contacts', {'email': email, 'name': name});

  Future<void> deleteContact(String email) =>
      _send('DELETE', '/contacts/${Uri.encodeComponent(email)}');
}
