import 'dart:async';

import 'package:camera/camera.dart';
import 'package:flutter/material.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import '../services/chunk_recorder.dart';
import '../services/upload_queue.dart';

/// Starts recording as soon as the camera is ready. Keeps recording in
/// 10 s chunks until Stop. If the app is sent to the background the current
/// chunk is saved, and recording continues in the same session on return.
class RecordScreen extends StatefulWidget {
  const RecordScreen({super.key});

  @override
  State<RecordScreen> createState() => _RecordScreenState();
}

class _RecordScreenState extends State<RecordScreen> with WidgetsBindingObserver {
  final _rec = ChunkRecorder();
  final _queue = UploadQueue.instance;
  Timer? _clock;
  String? _fatal;
  bool _stopping = false;
  bool _sessionStarted = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WakelockPlus.enable();
    _clock = Timer.periodic(const Duration(seconds: 1), (_) => setState(() {}));
    _begin();
  }

  Future<void> _begin() async {
    try {
      await _rec.initCamera();
      await _rec.start(resumeLocalId: _sessionStarted ? _rec.localId : null);
      _sessionStarted = true;
    } on CameraException catch (e) {
      setState(() => _fatal = e.code == 'CameraAccessDenied' || e.code == 'AudioAccessDenied'
          ? 'Camera and microphone permission are required.'
          : 'Camera error: ${e.description}');
    } catch (e) {
      setState(() => _fatal = 'Could not start recording: $e');
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!_sessionStarted || _stopping) return;
    if (state == AppLifecycleState.inactive || state == AppLifecycleState.paused) {
      if (_rec.recording) {
        _rec.pause().then((_) => _rec.disposeCamera());
      }
    } else if (state == AppLifecycleState.resumed && !_rec.recording && _rec.controller == null) {
      _begin();
    }
  }

  Future<void> _stop() async {
    if (_stopping) return;
    setState(() => _stopping = true);
    final total = await _rec.stop();
    await _rec.disposeCamera();
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text('Saved $total chunk(s). They upload in the background and are merged into one video.'),
    ));
    Navigator.of(context).pop();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    WakelockPlus.disable();
    _clock?.cancel();
    _rec.dispose();
    super.dispose();
  }

  String _elapsed() {
    final s = _rec.startedAt == null ? 0 : DateTime.now().difference(_rec.startedAt!).inSeconds;
    return '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final c = _rec.controller;
    return PopScope(
      canPop: !_rec.recording,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _stop(); // back button = Stop, never lose the session silently
      },
      child: Scaffold(
        backgroundColor: Colors.black,
        body: SafeArea(
          child: _fatal != null
              ? _Message(text: _fatal!, onBack: () => Navigator.of(context).pop())
              : Stack(
                  fit: StackFit.expand,
                  children: [
                    if (c != null && c.value.isInitialized)
                      Center(child: CameraPreview(c))
                    else
                      const Center(child: CircularProgressIndicator()),
                    Positioned(
                      top: 12,
                      left: 12,
                      right: 12,
                      child: ListenableBuilder(
                        listenable: Listenable.merge([_rec, _queue]),
                        builder: (_, _) => _StatusBar(
                          recording: _rec.recording,
                          elapsed: _elapsed(),
                          saved: _rec.chunksSaved,
                          pending: _queue.pendingChunks,
                          offline: _queue.lastError != null,
                          error: _rec.error,
                        ),
                      ),
                    ),
                    Positioned(
                      bottom: 32,
                      left: 0,
                      right: 0,
                      child: Center(
                        child: FilledButton.icon(
                          style: FilledButton.styleFrom(
                            backgroundColor: Colors.white,
                            foregroundColor: Colors.red.shade800,
                            padding: const EdgeInsets.symmetric(horizontal: 36, vertical: 18),
                          ),
                          onPressed: _rec.recording && !_stopping ? _stop : null,
                          icon: _stopping
                              ? const SizedBox.square(dimension: 20, child: CircularProgressIndicator(strokeWidth: 2))
                              : const Icon(Icons.stop_circle, size: 28),
                          label: const Text('STOP', style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
                        ),
                      ),
                    ),
                  ],
                ),
        ),
      ),
    );
  }
}

class _StatusBar extends StatelessWidget {
  const _StatusBar({
    required this.recording,
    required this.elapsed,
    required this.saved,
    required this.pending,
    required this.offline,
    this.error,
  });
  final bool recording, offline;
  final String elapsed;
  final int saved, pending;
  final String? error;

  @override
  Widget build(BuildContext context) {
    const style = TextStyle(color: Colors.white, fontWeight: FontWeight.w600);
    return DecoratedBox(
      decoration: BoxDecoration(color: Colors.black54, borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(children: [
              Icon(Icons.fiber_manual_record, color: recording ? Colors.red : Colors.grey, size: 18),
              const SizedBox(width: 6),
              Text(recording ? 'REC $elapsed' : 'Paused', style: style),
              const Spacer(),
              Text('$saved saved', style: style),
            ]),
            const SizedBox(height: 4),
            Text(
              pending == 0
                  ? 'All chunks uploaded'
                  : offline
                      ? '$pending waiting for network (kept on phone)'
                      : 'Uploading $pending…',
              style: style.copyWith(fontWeight: FontWeight.normal),
            ),
            if (error != null) Text(error!, style: const TextStyle(color: Colors.orangeAccent)),
          ],
        ),
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.text, required this.onBack});
  final String text;
  final VoidCallback onBack;

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(text, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white, fontSize: 18)),
            const SizedBox(height: 16),
            FilledButton(onPressed: onBack, child: const Text('Back')),
          ]),
        ),
      );
}
