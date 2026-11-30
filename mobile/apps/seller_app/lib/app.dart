import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'screens/common.dart';
import 'screens/earnings_screen.dart';
import 'screens/login_screen.dart';
import 'screens/orders_screen.dart';
import 'screens/products_screen.dart';

/// Seller app (Phase 9): approved marketplace sellers manage their products, stock,
/// orders and earnings. It talks only to `/api/v1/seller`, which scopes every call to
/// the signed-in seller; the store's own data is never reachable from here.
class SellerApp extends StatelessWidget {
  const SellerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return TenantBootstrapGate(
      builder: (context, bootstrap, theme) => MaterialApp(
        title: '${bootstrap.branding.storeName} Seller',
        theme: theme,
        debugShowCheckedModeBanner: false,
        home: SellerRoot(bootstrap: bootstrap),
      ),
    );
  }
}

/// Whether the store currently runs a marketplace (module enabled AND switched on).
final marketplaceOpenProvider = FutureProvider<bool>((ref) async {
  final res = await ref
      .watch(apiClientProvider)
      .dio
      .get<Map<String, dynamic>>('/api/v1/store/marketplace');
  return res.data?['enabled'] == true;
});

class SellerRoot extends ConsumerWidget {
  const SellerRoot({super.key, required this.bootstrap});

  final StoreBootstrap bootstrap;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!bootstrap.hasModule('multivendor')) {
      return SellerStatusScreen(bootstrap: bootstrap);
    }
    final open = ref.watch(marketplaceOpenProvider);
    return open.when(
      loading: () => const Scaffold(body: Center(child: CircularProgressIndicator())),
      error: (e, _) => Scaffold(
        body: ErrorView(error: e, onRetry: () => ref.invalidate(marketplaceOpenProvider)),
      ),
      data: (isOpen) {
        if (!isOpen) return SellerStatusScreen(bootstrap: bootstrap, closed: true);
        final session = ref.watch(sessionProvider);
        return session.when(
          loading: () => const Scaffold(body: Center(child: CircularProgressIndicator())),
          error: (e, _) => Scaffold(
            body: ErrorView(error: e, onRetry: () => ref.invalidate(sessionProvider)),
          ),
          data: (user) => user == null
              ? SellerLoginScreen(storeName: bootstrap.branding.storeName)
              : SellerHome(storeName: bootstrap.branding.storeName),
        );
      },
    );
  }
}

class SellerStatusScreen extends StatelessWidget {
  const SellerStatusScreen({super.key, required this.bootstrap, this.closed = false});

  final StoreBootstrap bootstrap;
  final bool closed;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('${bootstrap.branding.storeName} · Seller')),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.info_outline, size: 48, color: Theme.of(context).colorScheme.primary),
              const SizedBox(height: 16),
              Text(
                closed
                    ? 'The marketplace is closed right now.'
                    : 'This store does not run a seller marketplace.',
                style: Theme.of(context).textTheme.titleMedium,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              Text(
                closed
                    ? 'Seller sign-in is available while the store runs its marketplace.'
                    : 'Ask the store owner to enable the multi-vendor module.',
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class SellerHome extends ConsumerStatefulWidget {
  const SellerHome({super.key, required this.storeName});

  final String storeName;

  @override
  ConsumerState<SellerHome> createState() => _SellerHomeState();
}

class _SellerHomeState extends ConsumerState<SellerHome> {
  int _tab = 0;

  static const _titles = ['Dashboard', 'Products', 'Orders', 'Earnings'];

  @override
  Widget build(BuildContext context) {
    final body = switch (_tab) {
      0 => DashboardScreen(onOpenOrders: () => setState(() => _tab = 2)),
      1 => const ProductsScreen(),
      2 => const OrdersScreen(),
      _ => const EarningsScreen(),
    };
    return Scaffold(
      appBar: AppBar(
        title: Text(_titles[_tab]),
        actions: [
          IconButton(
            tooltip: 'Sign out',
            icon: const Icon(Icons.logout),
            onPressed: () => ref.read(sessionProvider.notifier).logout(),
          ),
        ],
      ),
      body: body,
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.dashboard_outlined), label: 'Dashboard'),
          NavigationDestination(icon: Icon(Icons.inventory_2_outlined), label: 'Products'),
          NavigationDestination(icon: Icon(Icons.receipt_long_outlined), label: 'Orders'),
          NavigationDestination(
            icon: Icon(Icons.account_balance_wallet_outlined),
            label: 'Earnings',
          ),
        ],
      ),
    );
  }
}
