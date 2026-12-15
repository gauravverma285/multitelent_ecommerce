import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// In-app account deletion (a Google Play requirement for apps with sign-up).
class DeleteAccountScreen extends ConsumerStatefulWidget {
  const DeleteAccountScreen({super.key});

  @override
  ConsumerState<DeleteAccountScreen> createState() => _DeleteAccountScreenState();
}

class _DeleteAccountScreenState extends ConsumerState<DeleteAccountScreen> {
  final _password = TextEditingController();
  bool _confirmed = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _password.dispose();
    super.dispose();
  }

  Future<void> _delete() async {
    // Captured first: signing out redirects away from this screen.
    final router = GoRouter.of(context);
    final messenger = ScaffoldMessenger.of(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(sessionProvider.notifier).deleteAccount(_password.text);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
      return;
    }
    router.go('/');
    messenger.showSnackBar(const SnackBar(content: Text('Your account is deleted.')));
  }

  @override
  Widget build(BuildContext context) {
    final email = ref.watch(sessionProvider).value?.email ?? '';
    return Scaffold(
      appBar: AppBar(title: const Text('Delete account')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text('Deleting your account removes, straight away and for good:'),
          const SizedBox(height: 8),
          const Text(
            '• your name, email address, phone number and password\n'
            '• your saved addresses, wishlist and cart\n'
            '• reviews you wrote and your notification settings\n'
            '• the sign-in on every phone and browser',
          ),
          const SizedBox(height: 12),
          const Text(
            'We keep the records of orders you placed, because tax law requires us to. Orders on '
            'their way are still delivered; updates go to the email address on the order.',
          ),
          const SizedBox(height: 16),
          if (email.isNotEmpty) Text('Signed in as $email'),
          const SizedBox(height: 8),
          TextField(
            key: const Key('delete-password'),
            controller: _password,
            obscureText: true,
            autofillHints: const [AutofillHints.password],
            decoration: InputDecoration(labelText: 'Your password', errorText: _error),
            onChanged: (_) => setState(() {}),
          ),
          CheckboxListTile(
            key: const Key('delete-confirm'),
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            value: _confirmed,
            onChanged: (v) => setState(() => _confirmed = v ?? false),
            title: const Text('I understand this cannot be undone.'),
          ),
          const SizedBox(height: 8),
          FilledButton(
            key: const Key('delete-submit'),
            style: FilledButton.styleFrom(backgroundColor: Theme.of(context).colorScheme.error),
            onPressed: _busy || !_confirmed || _password.text.isEmpty ? null : _delete,
            child: Text(_busy ? 'Deleting…' : 'Delete my account'),
          ),
        ],
      ),
    );
  }
}
