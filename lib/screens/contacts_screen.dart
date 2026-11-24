import 'package:flutter/material.dart';

import '../services/api_client.dart';

/// Emergency contacts get an email when SOS starts and when the video is
/// ready. AWS SNS asks each contact to confirm once by email.
class ContactsScreen extends StatefulWidget {
  const ContactsScreen({super.key});

  @override
  State<ContactsScreen> createState() => _ContactsScreenState();
}

class _ContactsScreenState extends State<ContactsScreen> {
  final _api = ApiClient.instance;
  late Future<List<Map<String, dynamic>>> _future = _api.listContacts();

  void _reload() => setState(() => _future = _api.listContacts());

  void _toast(String msg) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  Future<void> _add() async {
    final email = TextEditingController();
    final name = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add contact'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: name, decoration: const InputDecoration(labelText: 'Name')),
          TextField(
            controller: email,
            decoration: const InputDecoration(labelText: 'Email'),
            keyboardType: TextInputType.emailAddress,
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await _api.addContact(email.text.trim(), name.text.trim());
      _toast('Added. ${email.text.trim()} must click the confirmation link AWS just emailed.');
      _reload();
    } on ApiException catch (e) {
      _toast(e.message);
    }
  }

  Future<void> _delete(String email) async {
    try {
      await _api.deleteContact(email);
      _reload();
    } on ApiException catch (e) {
      _toast(e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Emergency contacts')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.person_add),
        label: const Text('Add'),
      ),
      body: RefreshIndicator(
        onRefresh: () async => _reload(),
        child: FutureBuilder(
          future: _future,
          builder: (context, snap) {
            if (snap.connectionState != ConnectionState.done) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snap.hasError) return ListView(children: [ListTile(title: Text('Could not load: ${snap.error}'))]);
            final items = snap.data!;
            if (items.isEmpty) {
              return ListView(children: const [
                ListTile(title: Text('No contacts yet. Add someone who should be alerted in an emergency.')),
              ]);
            }
            return ListView(children: [
              for (final c in items)
                ListTile(
                  leading: Icon(
                    c['confirmed'] == true ? Icons.mark_email_read : Icons.mark_email_unread,
                    color: c['confirmed'] == true ? Colors.green : Colors.orange,
                  ),
                  title: Text((c['name'] as String?)?.isNotEmpty == true ? c['name'] as String : c['email'] as String),
                  subtitle: Text('${c['email']} · ${c['confirmed'] == true ? 'confirmed' : 'waiting for email confirmation'}'),
                  trailing: IconButton(
                    icon: const Icon(Icons.delete_outline),
                    onPressed: () => _delete(c['email'] as String),
                  ),
                ),
            ]);
          },
        ),
      ),
    );
  }
}
