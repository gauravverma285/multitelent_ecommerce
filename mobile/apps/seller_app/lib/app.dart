import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';

/// Phase 1 scaffold of the seller app.
///
/// It shares the tenant bootstrap, theming, secure token storage and the
/// refresh-aware API client with the customer app (via commerce_core), and
/// targets the `/api/v1/seller` namespace. Seller accounts, sign-in and all
/// seller features ship with the multi-vendor module in Phase 9, so no sign-in
/// form is offered yet.
class SellerApp extends StatelessWidget {
  const SellerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return TenantBootstrapGate(
      builder: (context, bootstrap, theme) => MaterialApp(
        title: '${bootstrap.branding.storeName} Seller',
        theme: theme,
        debugShowCheckedModeBanner: false,
        home: SellerStatusScreen(bootstrap: bootstrap),
      ),
    );
  }
}

class SellerStatusScreen extends StatelessWidget {
  const SellerStatusScreen({super.key, required this.bootstrap});

  final StoreBootstrap bootstrap;

  @override
  Widget build(BuildContext context) {
    final marketplace = bootstrap.hasModule('multivendor');
    return Scaffold(
      appBar: AppBar(title: Text('${bootstrap.branding.storeName} · Seller')),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                marketplace ? Icons.storefront_outlined : Icons.info_outline,
                size: 48,
                color: Theme.of(context).colorScheme.primary,
              ),
              const SizedBox(height: 16),
              Text(
                marketplace
                    ? 'Seller accounts are not open yet.'
                    : 'This store does not run a seller marketplace.',
                style: Theme.of(context).textTheme.titleMedium,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              Text(
                marketplace
                    ? 'Seller sign-in, products, orders and payouts will be available here soon.'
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
