import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

import 'api_client.dart';

/// Crash-safe upload queue.
///
/// Every recording session is a folder on the phone:
///   `pending/{localId}/session.json`     state (remote id, location, ended…)
///   `pending/{localId}/chunk_00001.mp4`  chunks waiting for upload
///
/// The folder *is* the queue: a chunk file is deleted only after S3 accepted
/// it, so nothing is lost if the app crashes, the phone reboots or the
/// network drops. The worker resumes from the folder on next app start.
/// Sessions can even start offline: the backend session is created later.
class UploadQueue extends ChangeNotifier {
  UploadQueue._();
  static final instance = UploadQueue._();

  final _api = ApiClient.instance;
  late Directory _root;
  bool _started = false;
  bool _working = false;
  Completer<void>? _wake;

  int pendingChunks = 0;
  bool uploading = false;
  String? lastError;
  DateTime? lastSuccess;

  Future<void> start() async {
    if (_started) return;
    _started = true;
    _root = Directory(p.join((await getApplicationDocumentsDirectory()).path, 'pending'));
    await _root.create(recursive: true);
    await _refreshCount();
    unawaited(_loop());
  }

  // ---------------------------------------------------------------- recording API

  Future<String> createLocalSession() async {
    final id = '${DateTime.now().millisecondsSinceEpoch}';
    final dir = Directory(p.join(_root.path, id));
    await dir.create(recursive: true);
    await _writeState(id, {
      'localId': id,
      'remoteId': null,
      'startedAt': DateTime.now().millisecondsSinceEpoch,
      'location': null,
      'ended': false,
      'totalChunks': null,
      'endSent': false,
    });
    return id;
  }

  Future<void> setLocation(String localId, double lat, double lng, double accuracy) =>
      _updateState(localId, (s) => s['location'] = {'lat': lat, 'lng': lng, 'accuracy': accuracy});

  /// Moves a finished chunk recording into the queue.
  Future<void> addChunk(String localId, int n, String recordedPath) async {
    final dest = p.join(_root.path, localId, 'chunk_${n.toString().padLeft(5, '0')}.mp4');
    try {
      await File(recordedPath).rename(dest);
    } on FileSystemException {
      await File(recordedPath).copy(dest); // different filesystem
      await File(recordedPath).delete();
    }
    await _refreshCount();
    wake();
  }

  Future<void> markEnded(String localId, int totalChunks) async {
    await _updateState(localId, (s) {
      s['ended'] = true;
      s['totalChunks'] = totalChunks;
    });
    wake();
  }

  /// The remote session id, once the backend session exists.
  Future<String?> remoteId(String localId) async => (await _readState(localId))?['remoteId'] as String?;

  /// Drops any chunks still on the phone for a backend session the user
  /// deleted, so they are not uploaded afterwards.
  Future<void> discardRemote(String remoteId) async {
    if (!_started) return;
    await for (final e in _root.list()) {
      if (e is! Directory) continue;
      final state = await _readState(p.basename(e.path));
      if (state?['remoteId'] == remoteId) await e.delete(recursive: true);
    }
    await _refreshCount();
  }

  void wake() {
    if (_wake != null && !_wake!.isCompleted) _wake!.complete();
  }

  // ---------------------------------------------------------------- worker

  Future<void> _loop() async {
    var backoff = 0;
    while (true) {
      bool didWork;
      try {
        didWork = await _processOnce();
        backoff = 0;
        lastError = null;
      } catch (e) {
        lastError = e.toString();
        didWork = false;
        backoff = min(backoff + 1, 5); // 2, 4, 8, 16, 32 s
        debugPrint('upload queue error: $e');
      }
      uploading = false;
      await _refreshCount();
      if (didWork) continue;
      _wake = Completer<void>();
      final wait = backoff == 0 ? const Duration(seconds: 15) : Duration(seconds: 1 << backoff);
      await Future.any([_wake!.future, Future.delayed(wait)]);
    }
  }

  /// Uploads at most one item. Returns true if it did something.
  Future<bool> _processOnce() async {
    if (_working) return false;
    _working = true;
    try {
      final dirs = (await _root.list().where((e) => e is Directory).toList())
        ..sort((a, b) => a.path.compareTo(b.path)); // oldest session first
      for (final dir in dirs.cast<Directory>()) {
        final id = p.basename(dir.path);
        final state = await _readState(id);
        if (state == null) continue;

        // 1. Create the backend session (wait up to 5 s for GPS first).
        if (state['remoteId'] == null) {
          final age = DateTime.now().millisecondsSinceEpoch - (state['startedAt'] as int);
          if (state['location'] == null && age < 5000) continue;
          final loc = state['location'] as Map<String, dynamic>?;
          uploading = true;
          notifyListeners();
          final rid = await _api.startSession(
              lat: (loc?['lat'] as num?)?.toDouble(),
              lng: (loc?['lng'] as num?)?.toDouble(),
              accuracy: (loc?['accuracy'] as num?)?.toDouble());
          await _updateState(id, (s) => s['remoteId'] = rid);
          return true;
        }
        final rid = state['remoteId'] as String;

        // 2. Upload the oldest chunk.
        final chunks = (await dir.list().where((e) => e.path.endsWith('.mp4')).toList())
          ..sort((a, b) => a.path.compareTo(b.path));
        if (chunks.isNotEmpty) {
          final file = chunks.first as File;
          final n = int.parse(RegExp(r'chunk_(\d+)\.mp4$').firstMatch(file.path)!.group(1)!);
          uploading = true;
          notifyListeners();
          if (await _forgotten(id, () async {
            final target = await _api.uploadUrl(rid, n);
            await _api.putChunk(target, await file.readAsBytes());
          })) {
            return true;
          }
          await file.delete();
          lastSuccess = DateTime.now();
          return true;
        }

        // 3. Tell the backend we stopped (it then merges).
        if (state['ended'] == true && state['endSent'] != true) {
          if (await _forgotten(id, () => _api.endSession(rid, state['totalChunks'] as int))) {
            return true;
          }
          await _updateState(id, (s) => s['endSent'] = true);
          return true;
        }

        // 4. Fully delivered: remove the folder.
        if (state['ended'] == true && state['endSent'] == true) {
          await dir.delete(recursive: true);
          return true;
        }
      }
      return false;
    } finally {
      _working = false;
    }
  }

  /// Runs [call]. If the backend answers 404 (it no longer knows this
  /// session, e.g. after switching lab accounts) the session is reset so a
  /// fresh backend session is created. Returns true in that case.
  /// Already-uploaded chunks are gone from the phone, so only the rest is resent.
  Future<bool> _forgotten(String id, Future<void> Function() call) async {
    try {
      await call();
      return false;
    } on ApiException catch (e) {
      if (e.statusCode != 404) rethrow;
      await _updateState(id, (s) => s
        ..['remoteId'] = null
        ..['endSent'] = false);
      return true;
    }
  }

  // ---------------------------------------------------------------- state files

  File _stateFile(String id) => File(p.join(_root.path, id, 'session.json'));

  Future<Map<String, dynamic>?> _readState(String id) async {
    final f = _stateFile(id);
    if (!await f.exists()) return null;
    try {
      return jsonDecode(await f.readAsString()) as Map<String, dynamic>;
    } on FormatException {
      return null;
    }
  }

  Future<void> _writeState(String id, Map<String, dynamic> state) async {
    // Write-then-rename so a crash never leaves a half-written file.
    final tmp = File('${_stateFile(id).path}.tmp');
    await tmp.writeAsString(jsonEncode(state), flush: true);
    await tmp.rename(_stateFile(id).path);
  }

  Future<void> _updateState(String id, void Function(Map<String, dynamic>) change) async {
    final s = await _readState(id);
    if (s == null) return;
    change(s);
    await _writeState(id, s);
  }

  Future<void> _refreshCount() async {
    var count = 0;
    if (await _root.exists()) {
      await for (final e in _root.list(recursive: true)) {
        if (e.path.endsWith('.mp4')) count++;
      }
    }
    pendingChunks = count;
    notifyListeners();
  }
}
