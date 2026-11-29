import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:seller_app/app.dart';

StoreBootstrap _bootstrap(Set<String> modules) => StoreBootstrap(
  tenantId: 't1',
  slug: 'demo',
  name: 'Demo Store',
  currency: 'INR',
  locale: 'en',
  branding: const StoreBranding(
    storeName: 'Demo Store',
    primaryColor: '#111827',
    secondaryColor: '#f59e0b',
  ),
  modules: modules,
);

void main() {
  testWidgets('explains when the marketplace module is disabled', (tester) async {
    await tester.pumpWidget(MaterialApp(home: SellerStatusScreen(bootstrap: _bootstrap({'core'}))));
    expect(find.text('This store does not run a seller marketplace.'), findsOneWidget);
  });

  testWidgets('does not offer sign-in before seller accounts exist', (tester) async {
    await tester.pumpWidget(
      MaterialApp(home: SellerStatusScreen(bootstrap: _bootstrap({'core', 'multivendor'}))),
    );
    expect(find.text('Seller accounts are not open yet.'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
  });

  test('targets the seller API namespace', () {
    expect(AppRealm.seller.prefix, '/api/v1/seller');
  });
}
