import 'dart:async';

import 'package:camera/camera.dart';
import 'package:flutter/foundation.dart';
import 'package:geolocator/geolocator.dart';

import 'upload_queue.dart';

/// Records video as independent 10-second MP4 chunks.
///
/// Each chunk is a complete, playable file the moment it is saved, so if the
/// phone dies only the chunk currently being recorded (≤10 s) is lost.
class ChunkRecorder extends ChangeNotifier {
  ChunkRecorder({this.chunkLength = const Duration(seconds: 10)});

  final Duration chunkLength;
  final _queue = UploadQueue.instance;

  CameraController? controller;
  String? localId;
  int chunksSaved = 0;
  bool recording = false;
  DateTime? startedAt;
  String? error;

  Timer? _timer;
  Future<void> _busy = Future.value(); // serialises stop/start of chunks

  Future<void> initCamera() async {
    final cameras = await availableCameras();
    if (cameras.isEmpty) throw StateError('No camera found');
    final back = cameras.firstWhere((c) => c.lensDirection == CameraLensDirection.back,
        orElse: () => cameras.first);
    // 720p keeps a 10 s chunk around 5–10 MB: quick to upload on mobile data.
    final c = CameraController(back, ResolutionPreset.high, enableAudio: true);
    await c.initialize();
    controller = c;
    notifyListeners();
  }

  /// Starts a new emergency session (or continues [resumeLocalId]).
  Future<void> start({String? resumeLocalId}) async {
    final c = controller;
    if (c == null || recording) return;
    if (resumeLocalId == null) {
      localId = await _queue.createLocalSession();
      chunksSaved = 0;
      startedAt = DateTime.now();
      unawaited(_captureLocation(localId!));
    }
    await c.startVideoRecording();
    recording = true;
    _timer = Timer.periodic(chunkLength, (_) => _rotate());
    notifyListeners();
  }

  /// Close the current chunk and immediately start the next one.
  Future<void> _rotate() => _busy = _busy.then((_) async {
        final c = controller;
        if (!recording || c == null || !c.value.isRecordingVideo) return;
        try {
          final file = await c.stopVideoRecording();
          await c.startVideoRecording(); // restart first: keeps the gap tiny
          await _save(file);
        } catch (e) {
          error = 'Recording error: $e';
          notifyListeners();
        }
      });

  Future<void> _save(XFile file) async {
    chunksSaved++;
    await _queue.addChunk(localId!, chunksSaved, file.path);
    notifyListeners();
  }

  /// Saves the in-progress chunk without ending the session (app going to
  /// background: Android releases the camera, so we flush what we have).
  Future<void> pause() => _busy = _busy.then((_) async {
        _timer?.cancel();
        final c = controller;
        if (recording && c != null && c.value.isRecordingVideo) {
          try {
            await _save(await c.stopVideoRecording());
          } catch (e) {
            debugPrint('pause flush failed: $e');
          }
        }
        recording = false;
        notifyListeners();
      });

  /// User pressed Stop: save the last chunk and tell the queue the total.
  Future<int> stop() async {
    await pause();
    if (localId != null) await _queue.markEnded(localId!, chunksSaved);
    return chunksSaved;
  }

  Future<void> _captureLocation(String id) async {
    try {
      if (!await Geolocator.isLocationServiceEnabled()) return;
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) return;
      final pos = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(
            accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 8)),
      );
      await _queue.setLocation(id, pos.latitude, pos.longitude, pos.accuracy);
    } catch (e) {
      debugPrint('location unavailable: $e');
    }
  }

  Future<void> disposeCamera() async {
    _timer?.cancel();
    final c = controller;
    controller = null;
    await c?.dispose();
  }

  @override
  void dispose() {
    disposeCamera();
    super.dispose();
  }
}
