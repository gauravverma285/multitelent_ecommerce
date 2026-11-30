import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:seller_app/app.dart';
import 'package:seller_app/screens/common.dart';
import 'package:seller_app/screens/earnings_screen.dart';
import 'package:seller_app/screens/login_screen.dart';
import 'package:seller_app/screens/orders_screen.dart';
import 'package:seller_app/screens/products_screen.dart';
import 'package:seller_app/seller_api.dart';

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

const _balance = {
  'available': '1000.00',
  'held': '1800.00',
  'paid_out': '800.00',
  'lifetime_earnings': '1800.00',
};

Map<String, dynamic> _order(String status) => {
  'id': 'so1',
  'number': 'A1001-V1',
  'status': status,
  'subtotal': '2000.00',
  'commission_total': '200.00',
  'earning_total': '1800.00',
  'payment_method': 'cod',
  'created_at': '2026-11-30T10:00:00Z',
  'lines': [
    {
      'product_name': 'Vase',
      'variant_label': '',
      'sku': 'VAS-S',
      'quantity': 2,
      'line_total': '2000.00',
    },
  ],
  'shipping_address': status == 'pending'
      ? {'city': 'Bengaluru', 'state': 'Karnataka', 'postal_code': '560001'}
      : {'full_name': 'Asha Rao', 'line1': '12 MG Road', 'city': 'Bengaluru'},
  'tracking': status == 'dispatched'
      ? {'carrier': 'Delhivery', 'number': 'DL-1', 'url': '', 'status': 'shipped'}
      : null,
};

class FakeApi implements SellerApi {
  final calls = <String>[];
  String status = 'pending';
  Map<String, dynamic>? lastBody;

  @override
  Future<SellerOrder> order(String id) async => SellerOrder.fromJson(_order(status));

  @override
  Future<SellerOrder> act(String id, String action, [Map<String, dynamic>? body]) async {
    calls.add(action);
    lastBody = body;
    status = switch (action) {
      'accept' => 'accepted',
      'pack' => 'packed',
      'dispatch' => 'dispatched',
      _ => 'rejected',
    };
    return SellerOrder.fromJson(_order(status));
  }

  @override
  Future<List<SellerOrder>> orders({String? status}) async => [
    SellerOrder.fromJson(_order('pending')),
  ];

  @override
  Future<Dashboard> dashboard({int days = 30}) async => Dashboard.fromJson({
    'orders': 3,
    'sales': '4500.00',
    'earnings': '4050.00',
    'pending': 2,
    'balance': _balance,
    'top_products': [
      {'name': 'Vase', 'units': 3, 'sales': '3000.00'},
    ],
  });

  @override
  Future<Earnings> earnings() async => Earnings.fromJson({
    'balance': _balance,
    'entries': [
      {
        'kind': 'earning',
        'amount': '1800.00',
        'reference': 'A1001-V1',
        'created_at': '2026-11-30T10:00:00Z',
      },
    ],
  });

  @override
  Future<List<Map<String, dynamic>>> payouts() async => [];

  @override
  Future<List<SellerProduct>> products() async => [
    SellerProduct.fromJson({
      'id': 'p1',
      'name': 'Vase',
      'status': 'active',
      'approval_status': 'rejected',
      'rejection_reason': 'Blurry photos',
      'description': '',
      'variants': [
        {'id': 'v1', 'sku': 'VAS-S', 'price': '1000.00'},
      ],
      'media': [],
    }),
  ];

  @override
  Future<List<StockRow>> stock() async => [
    StockRow.fromJson({
      'variant': 'v1',
      'product': 'Vase',
      'sku': 'VAS-S',
      'on_hand': 4,
      'reserved': 1,
    }),
  ];

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _wrap(Widget child, FakeApi api) => ProviderScope(
  overrides: [sellerApiProvider.overrideWithValue(api)],
  child: MaterialApp(home: child),
);

void main() {
  testWidgets('explains when the marketplace module is disabled', (tester) async {
    await tester.pumpWidget(MaterialApp(home: SellerStatusScreen(bootstrap: _bootstrap({'core'}))));
    expect(find.text('This store does not run a seller marketplace.'), findsOneWidget);
  });

  testWidgets('explains when the marketplace is switched off', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: SellerStatusScreen(bootstrap: _bootstrap({'core', 'multivendor'}), closed: true),
      ),
    );
    expect(find.text('The marketplace is closed right now.'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
  });

  testWidgets('sign-in form validates before calling the API', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(home: SellerLoginScreen(storeName: 'Demo Store')),
      ),
    );
    await tester.tap(find.byKey(const Key('seller-submit')));
    await tester.pump();
    expect(find.text('Enter a valid email address.'), findsOneWidget);
    expect(find.text('This field is required.'), findsOneWidget);
  });

  testWidgets('order: accept reveals the address, then pack and dispatch', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(_wrap(const OrderDetailScreen(id: 'so1'), api));
    await tester.pumpAndSettle();
    expect(find.textContaining('The full address appears once you accept.'), findsOneWidget);
    expect(find.text('-₹200.00'), findsOneWidget);
    expect(find.text('₹1,800.00'), findsWidgets);

    await tester.tap(find.byKey(const Key('order-accept')));
    await tester.pumpAndSettle();
    expect(find.text('ACCEPTED'), findsOneWidget);
    expect(find.textContaining('12 MG Road'), findsOneWidget);

    await tester.tap(find.byKey(const Key('order-pack')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('order-dispatch')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('dispatch-tracking')), 'DL-1');
    await tester.tap(find.byKey(const Key('dispatch-confirm')));
    await tester.pumpAndSettle();
    expect(api.calls, ['accept', 'pack', 'dispatch']);
    expect(api.lastBody, {'carrier': 'Delhivery', 'tracking_number': 'DL-1'});
    expect(find.text('DISPATCHED'), findsOneWidget);
    expect(find.text('Delhivery DL-1'), findsOneWidget);
  });

  testWidgets('dashboard highlights orders waiting for acceptance', (tester) async {
    var opened = false;
    await tester.pumpWidget(
      _wrap(Scaffold(body: DashboardScreen(onOpenOrders: () => opened = true)), FakeApi()),
    );
    await tester.pumpAndSettle();
    expect(find.text('2 new orders to accept'), findsOneWidget);
    expect(find.text('₹4,050.00'), findsOneWidget);
    await tester.tap(find.byKey(const Key('pending-orders')));
    expect(opened, isTrue);
  });

  testWidgets('products show review state, stock and store feedback', (tester) async {
    tester.view.physicalSize = const Size(1080, 3000);
    tester.view.devicePixelRatio = 1.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const ProductsScreen(), FakeApi()));
    await tester.pumpAndSettle();
    expect(find.text('Needs changes'), findsOneWidget);
    expect(find.textContaining('4 in stock'), findsOneWidget);
    await tester.tap(find.text('Vase'));
    await tester.pumpAndSettle();
    expect(find.text('The store asked for changes'), findsOneWidget);
    expect(find.text('4 on hand, 1 reserved'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('product-price')), 'abc');
    await tester.tap(find.byKey(const Key('product-save')));
    await tester.pump();
    expect(find.text('Enter a price like 499 or 499.50.'), findsOneWidget);
  });

  testWidgets('earnings show held and available balances', (tester) async {
    await tester.pumpWidget(_wrap(const Scaffold(body: EarningsScreen()), FakeApi()));
    await tester.pumpAndSettle();
    expect(find.text('On hold (return window)'), findsOneWidget);
    expect(find.text('Delivered order'), findsOneWidget);
  });

  testWidgets('orders list shows the seller earning per order', (tester) async {
    await tester.pumpWidget(_wrap(const Scaffold(body: OrdersScreen()), FakeApi()));
    await tester.pumpAndSettle();
    expect(find.text('A1001-V1'), findsOneWidget);
    expect(find.textContaining('2 items · pending · COD'), findsOneWidget);
  });

  test('formats rupees with Indian digit grouping', () {
    expect(rupees('1234567.5'), '₹12,34,567.50');
    expect(rupees('999'), '₹999.00');
    expect(rupees('-900'), '-₹900.00');
    expect(rupees(null), '—');
  });

  test('targets the seller API namespace', () {
    expect(AppRealm.seller.prefix, '/api/v1/seller');
  });
}
