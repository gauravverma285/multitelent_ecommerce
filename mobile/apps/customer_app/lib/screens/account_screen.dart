import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class AccountScreen extends ConsumerWidget {
  const AccountScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider).value;
    if (user == null) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    return Scaffold(
      appBar: AppBar(title: const Text('My account')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          ListTile(title: const Text('Name'), subtitle: Text(user.displayName)),
          ListTile(title: const Text('Email'), subtitle: Text(user.email)),
          ListTile(
            title: const Text('Email verified'),
            subtitle: Text(
              user.emailVerified ? 'Yes' : 'Check your inbox for the verification link',
            ),
          ),
          ListTile(
            leading: const Icon(Icons.location_on_outlined),
            title: const Text('Addresses'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push('/account/addresses'),
          ),
          ListTile(
            leading: const Icon(Icons.favorite_border),
            title: const Text('Wishlist'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push('/wishlist'),
          ),
          ListTile(
            key: const Key('account-recent'),
            leading: const Icon(Icons.history),
            title: const Text('Recently viewed'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push('/account/recently-viewed'),
          ),
          ListTile(
            leading: const Icon(Icons.receipt_long_outlined),
            title: const Text('Orders'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push('/orders'),
          ),
          ListTile(
            key: const Key('account-notifications'),
            leading: const Icon(Icons.notifications_outlined),
            title: const Text('Notifications'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push('/account/notifications'),
          ),
          PolicyLinks(onOpen: (kind) => context.push('/policies/$kind')),
          const SizedBox(height: 16),
          OutlinedButton(
            key: const Key('account-sign-out'),
            onPressed: () async {
              await ref.read(sessionProvider.notifier).logout();
              if (context.mounted) context.go('/');
            },
            child: const Text('Sign out'),
          ),
          const SizedBox(height: 8),
          TextButton(
            key: const Key('account-delete'),
            onPressed: () => context.push('/account/delete'),
            child: const Text('Delete account'),
          ),
        ],
      ),
    );
  }
}
