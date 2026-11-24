import 'package:flutter/material.dart';

import '../services/api_client.dart';
import 'session_detail_screen.dart';

class HistoryScreen extends StatefulWidget {
  const HistoryScreen({super.key});

  @override
  State<HistoryScreen> createState() => _HistoryScreenState();
}

class _HistoryScreenState extends State<HistoryScreen> {
  late Future<List<Map<String, dynamic>>> _future = ApiClient.instance.listSessions();

  Future<void> _refresh() async {
    setState(() => _future = ApiClient.instance.listSessions());
    await _future;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Recordings')),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: FutureBuilder(
          future: _future,
          builder: (context, snap) {
            if (snap.connectionState != ConnectionState.done) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snap.hasError) {
              return ListView(children: [
                Padding(padding: const EdgeInsets.all(24), child: Text('Could not load: ${snap.error}')),
              ]);
            }
            final items = snap.data!;
            if (items.isEmpty) {
              return ListView(children: const [
                Padding(padding: EdgeInsets.all(24), child: Text('No recordings yet.')),
              ]);
            }
            return ListView.separated(
              itemCount: items.length,
              separatorBuilder: (_, _) => const Divider(height: 1),
              itemBuilder: (context, i) {
                final s = items[i];
                final started = DateTime.fromMillisecondsSinceEpoch((s['startedAt'] as int) * 1000);
                return ListTile(
                  leading: StatusIcon(status: s['status'] as String),
                  title: Text(_fmt(started)),
                  subtitle: Text('${s['status']} · ${s['receivedChunks']} chunk(s)'
                      '${s['durationSeconds'] != null ? ' · ${s['durationSeconds']} s' : ''}'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.of(context)
                      .push(MaterialPageRoute(
                          builder: (_) => SessionDetailScreen(sessionId: s['sessionId'] as String)))
                      .then((_) => _refresh()),
                );
              },
            );
          },
        ),
      ),
    );
  }
}

String _fmt(DateTime d) =>
    '${d.year}-${_pad(d.month)}-${_pad(d.day)} ${_pad(d.hour)}:${_pad(d.minute)}:${_pad(d.second)}';
String _pad(int n) => n.toString().padLeft(2, '0');

class StatusIcon extends StatelessWidget {
  const StatusIcon({super.key, required this.status});
  final String status;

  @override
  Widget build(BuildContext context) => switch (status) {
        'COMPLETE' => const Icon(Icons.check_circle, color: Colors.green),
        'PARTIAL' => const Icon(Icons.warning_amber, color: Colors.orange),
        'MERGING' => const Icon(Icons.sync, color: Colors.blue),
        'RECORDING' => const Icon(Icons.fiber_manual_record, color: Colors.red),
        'FAILED' => const Icon(Icons.error, color: Colors.red),
        _ => const Icon(Icons.remove_circle_outline, color: Colors.grey),
      };
}
