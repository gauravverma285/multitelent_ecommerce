import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'screens/common.dart';
import 'screens/couriers_screen.dart';
import 'screens/earnings_screen.dart';
import 'screens/login_screen.dart';
import 'screens/orders_screen.dart';
import 'screens/products_screen.dart';

/// Seller app (Phase 9): approved marketplace sellers manage their products, stock,
/// orders and earnings. It talks only to `/api/v1/seller`, which scopes every call to
/// the signed-in seller; the store's own data is never reachable from here.
final _messenger = GlobalKey<ScaffoldMessengerState>();

/// The selected bottom tab; a tapped notification switches to Orders or Earnings.
class SellerTab extends Notifier<int> {
  @override
  int build() => 0;

  void select(int tab) => state = tab;
}

final sellerTabProvider = NotifierProvider<SellerTab, int>(SellerTab.new);

class SellerApp extends ConsumerWidget {
  const SellerApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return TenantBootstrapGate(
      builder: (context, bootstrap, theme) => MaterialApp(
        title: '${bootstrap.branding.storeName} Seller',
        theme: theme,
        debugShowCheckedModeBanner: false,
        scaffoldMessengerKey: _messenger,
        builder: (context, child) => PushBinder(
          messengerKey: _messenger,
          onOpen: (data) => switch (data['type']) {
            'seller_order' => ref.read(sellerTabProvider.notifier).select(2),
            'payout' => ref.read(sellerTabProvider.notifier).select(3),
            _ => null,
          },
          child: child ?? const SizedBox.shrink(),
        ),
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
  static const _titles = ['Dashboard', 'Products', 'Orders', 'Earnings'];

  @override
  Widget build(BuildContext context) {
    final tab = ref.watch(sellerTabProvider);
    final select = ref.read(sellerTabProvider.notifier).select;
    final body = switch (tab) {
      0 => DashboardScreen(onOpenOrders: () => select(2)),
      1 => const ProductsScreen(),
      2 => const OrdersScreen(),
      _ => const EarningsScreen(),
    };
    return Scaffold(
      appBar: AppBar(
        title: Text(_titles[tab]),
        actions: [
          IconButton(
            key: const Key('seller-notifications'),
            tooltip: 'Notifications',
            icon: const Icon(Icons.notifications_outlined),
            onPressed: () => Navigator.of(context)
                .push(MaterialPageRoute<void>(builder: (_) => const NotificationSettingsScreen())),
          ),
          if (ref.watch(storeBootstrapProvider).value?.hasModule('couriers') ?? false)
            IconButton(
              key: const Key('seller-couriers'),
              tooltip: 'Courier accounts',
              icon: const Icon(Icons.local_shipping_outlined),
              onPressed: () =>
                  Navigator.of(context)
                      .push(MaterialPageRoute<void>(builder: (_) => const CourierAccountsScreen())),
            ),
          IconButton(
            key: const Key('seller-policies'),
            tooltip: 'Store policies',
            icon: const Icon(Icons.policy_outlined),
            onPressed: () => showModalBottomSheet<void>(
              context: context,
              showDragHandle: true,
              builder: (sheet) => SafeArea(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const ListTile(title: Text('Store policies')),
                    PolicyLinks(
                      onOpen: (kind) {
                        Navigator.of(sheet).pop();
                        Navigator.of(
                          context,
                        ).push(MaterialPageRoute<void>(builder: (_) => PolicyScreen(kind: kind)));
                      },
                    ),
                    if ((ref.read(storeBootstrapProvider).value?.policies ?? const []).isEmpty)
                      const Padding(
                        padding: EdgeInsets.fromLTRB(16, 0, 16, 24),
                        child: Text('The store has not published any policies yet.'),
                      ),
                  ],
                ),
              ),
            ),
          ),
          IconButton(
            tooltip: 'Sign out',
            icon: const Icon(Icons.logout),
            onPressed: () => ref.read(sessionProvider.notifier).logout(),
          ),
        ],
      ),
      body: body,
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: select,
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
