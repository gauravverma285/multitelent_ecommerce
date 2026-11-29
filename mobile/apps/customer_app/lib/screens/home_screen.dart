import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

/// Phase 1 home. Builder-driven homepage sections arrive in Phases 4 and 7.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final store = ref.watch(storeBootstrapProvider).requireValue;
    final user = ref.watch(sessionProvider).value;
    return Scaffold(
      appBar: AppBar(
        title: Text(store.branding.storeName),
        actions: [
          IconButton(
            tooltip: user == null ? 'Sign in' : 'My account',
            icon: const Icon(Icons.person_outline),
            onPressed: () => context.push(user == null ? '/login' : '/account'),
          ),
        ],
      ),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                'Welcome to ${store.branding.storeName}',
                style: Theme.of(context).textTheme.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              const Text(
                'Our catalogue is on its way. Create an account to be ready when we open.',
                textAlign: TextAlign.center,
              ),
              if (user == null) ...[
                const SizedBox(height: 24),
                FilledButton(
                  onPressed: () => context.push('/register'),
                  child: const Text('Create account'),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
