import 'package:amplify_flutter/amplify_flutter.dart';
import 'package:flutter/material.dart';

import '../services/upload_queue.dart';
import 'contacts_screen.dart';
import 'history_screen.dart';
import 'record_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final _queue = UploadQueue.instance;

  @override
  void initState() {
    super.initState();
    // Resumes any chunks left over from a crash, reboot or lost connection.
    _queue.start();
  }

  void _open(Widget screen) => Navigator.of(context).push(MaterialPageRoute(builder: (_) => screen));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        title: const Text('Emergency Cloud Cam'),
        actions: [
          IconButton(
            tooltip: 'Sign out',
            icon: const Icon(Icons.logout),
            onPressed: () => Amplify.Auth.signOut(),
          ),
        ],
      ),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            children: [
              ListenableBuilder(listenable: _queue, builder: (_, _) => _QueueStatus(queue: _queue)),
              Expanded(
                child: Center(
                  child: SizedBox.square(
                    dimension: 220,
                    child: FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: Colors.red.shade700,
                        foregroundColor: Colors.white,
                        shape: const CircleBorder(),
                        elevation: 8,
                      ),
                      onPressed: () => _open(const RecordScreen()),
                      child: const Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.videocam, size: 56),
                          SizedBox(height: 8),
                          Text('SOS', style: TextStyle(fontSize: 40, fontWeight: FontWeight.bold)),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              Text('Starts recording immediately and alerts your contacts.',
                  textAlign: TextAlign.center, style: theme.textTheme.bodyMedium),
              const SizedBox(height: 16),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      icon: const Icon(Icons.history),
                      label: const Text('Recordings'),
                      onPressed: () => _open(const HistoryScreen()),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: OutlinedButton.icon(
                      icon: const Icon(Icons.contacts),
                      label: const Text('Contacts'),
                      onPressed: () => _open(const ContactsScreen()),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _QueueStatus extends StatelessWidget {
  const _QueueStatus({required this.queue});
  final UploadQueue queue;

  @override
  Widget build(BuildContext context) {
    final (icon, color, text) = switch (queue) {
      _ when queue.pendingChunks == 0 && queue.lastError == null =>
        (Icons.cloud_done, Colors.green, 'All recordings are safely in the cloud'),
      _ when queue.lastError != null =>
        (Icons.cloud_off, Colors.orange, '${queue.pendingChunks} chunk(s) waiting – retrying when online'),
      _ => (Icons.cloud_upload, Colors.blue, 'Uploading ${queue.pendingChunks} chunk(s)…'),
    };
    return Card(
      child: ListTile(leading: Icon(icon, color: color), title: Text(text)),
    );
  }
}
