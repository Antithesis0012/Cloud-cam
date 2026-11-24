import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

import '../services/api_client.dart';
import '../services/upload_queue.dart';
import 'history_screen.dart';

/// Plays the merged video. Before the merge is done, individual chunks can
/// be played instead (they are viewable as soon as they are uploaded).
class SessionDetailScreen extends StatefulWidget {
  const SessionDetailScreen({super.key, required this.sessionId});
  final String sessionId;

  @override
  State<SessionDetailScreen> createState() => _SessionDetailScreenState();
}

class _SessionDetailScreenState extends State<SessionDetailScreen> {
  Map<String, dynamic>? _session;
  Object? _error;
  bool _deleting = false;
  VideoPlayerController? _player;
  String? _playing;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final s = await ApiClient.instance.getSession(widget.sessionId, includeChunks: true);
      setState(() {
        _session = s;
        _error = null;
      });
      if (s['videoUrl'] != null && _player == null) await _play(s['videoUrl'] as String, 'Full video');
    } catch (e) {
      setState(() => _error = e);
    }
  }

  Future<void> _play(String url, String label) async {
    final old = _player;
    final p = VideoPlayerController.networkUrl(Uri.parse(url));
    setState(() {
      _player = p;
      _playing = label;
    });
    await old?.dispose();
    await p.initialize();
    await p.play();
    if (mounted) setState(() {});
  }

  Future<void> _confirmDelete() async {
    final status = _session!['status'] as String;
    final messenger = ScaffoldMessenger.of(context);
    if (status == 'RECORDING' || status == 'MERGING') {
      messenger.showSnackBar(const SnackBar(
          content: Text('Still being processed. You can delete it once it has been merged.')));
      return;
    }
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete recording?'),
        content: const Text('The video and all its chunks are permanently deleted from the cloud. '
            'This cannot be undone.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: Theme.of(ctx).colorScheme.error),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _deleting = true);
    try {
      await _player?.pause();
      await ApiClient.instance.deleteSession(widget.sessionId);
      await UploadQueue.instance.discardRemote(widget.sessionId);
      messenger.showSnackBar(const SnackBar(content: Text('Recording deleted')));
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      setState(() => _deleting = false);
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  @override
  void dispose() {
    _player?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = _session;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Recording'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
          IconButton(
            tooltip: 'Delete recording',
            icon: const Icon(Icons.delete_outline),
            onPressed: s == null || _deleting ? null : _confirmDelete,
          ),
        ],
      ),
      body: _error != null
          ? Center(child: Text('Could not load: $_error'))
          : s == null
              ? const Center(child: CircularProgressIndicator())
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    if (_player != null) _PlayerView(player: _player!, label: _playing ?? ''),
                    const SizedBox(height: 12),
                    ListTile(
                      leading: StatusIcon(status: s['status'] as String),
                      title: Text(s['status'] as String),
                      subtitle: Text(_describe(s)),
                    ),
                    if (s['videoUrl'] != null)
                      ListTile(
                        leading: const Icon(Icons.movie),
                        title: const Text('Play full video'),
                        onTap: () => _play(s['videoUrl'] as String, 'Full video'),
                      ),
                    const Divider(),
                    Text('Chunks (watchable before merging)', style: Theme.of(context).textTheme.titleSmall),
                    for (final c in (s['chunks'] as List? ?? const []))
                      ListTile(
                        dense: true,
                        leading: const Icon(Icons.play_circle_outline),
                        title: Text('Chunk ${c['n']}'),
                        onTap: () => _play(c['url'] as String, 'Chunk ${c['n']}'),
                      ),
                  ],
                ),
    );
  }

  String _describe(Map<String, dynamic> s) {
    final parts = <String>['${s['receivedChunks']} chunk(s) received'];
    if (s['expectedChunks'] != null) parts.add('${s['expectedChunks']} expected');
    if (s['durationSeconds'] != null) parts.add('${s['durationSeconds']} s');
    if ((s['gaps'] as List).isNotEmpty) parts.add('missing: ${(s['gaps'] as List).join(', ')}');
    if ((s['corruptChunks'] as List).isNotEmpty) parts.add('unreadable: ${(s['corruptChunks'] as List).join(', ')}');
    if (s['status'] == 'RECORDING') parts.add('merges ~1 min after the last chunk');
    return parts.join(' · ');
  }
}

class _PlayerView extends StatelessWidget {
  const _PlayerView({required this.player, required this.label});
  final VideoPlayerController player;
  final String label;

  @override
  Widget build(BuildContext context) {
    if (!player.value.isInitialized) {
      return const AspectRatio(aspectRatio: 16 / 9, child: Center(child: CircularProgressIndicator()));
    }
    return Column(children: [
      AspectRatio(aspectRatio: player.value.aspectRatio, child: VideoPlayer(player)),
      VideoProgressIndicator(player, allowScrubbing: true),
      Row(children: [
        IconButton(
          icon: ValueListenableBuilder(
            valueListenable: player,
            builder: (_, v, _) => Icon(v.isPlaying ? Icons.pause : Icons.play_arrow),
          ),
          onPressed: () => player.value.isPlaying ? player.pause() : player.play(),
        ),
        Text(label),
      ]),
    ]);
  }
}
