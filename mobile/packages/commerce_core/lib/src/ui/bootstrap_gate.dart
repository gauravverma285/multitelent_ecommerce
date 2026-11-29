import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_exception.dart';
import '../models/models.dart';
import '../providers.dart';
import '../theme/tenant_theme.dart';

/// Loads the tenant bootstrap (branding, modules) before building the app,
/// and shows a branded-neutral loading / error screen meanwhile.
class TenantBootstrapGate extends ConsumerWidget {
  const TenantBootstrapGate({super.key, required this.builder});

  final Widget Function(BuildContext context, StoreBootstrap bootstrap, ThemeData theme) builder;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final bootstrap = ref.watch(storeBootstrapProvider);
    return bootstrap.when(
      data: (data) => builder(context, data, buildTenantTheme(data.branding)),
      loading: () => _shell(const Center(child: CircularProgressIndicator())),
      error: (error, _) => _shell(
        _BootstrapError(
          message: switch (error) {
            ApiException(status: 403) => 'This store is currently unavailable.',
            ApiException(status: 404) => 'This store could not be found.',
            ApiException(:final message) => message,
            _ => 'Something went wrong while loading the store.',
          },
          onRetry: () => ref.invalidate(storeBootstrapProvider),
        ),
      ),
    );
  }

  Widget _shell(Widget child) => MaterialApp(
    debugShowCheckedModeBanner: false,
    theme: buildTenantTheme(null),
    home: Scaffold(body: SafeArea(child: child)),
  );
}

class _BootstrapError extends StatelessWidget {
  const _BootstrapError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(message, textAlign: TextAlign.center),
          const SizedBox(height: 16),
          FilledButton(onPressed: onRetry, child: const Text('Try again')),
        ],
      ),
    ),
  );
}
