import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:customer_app/payment.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

/// Answers from a route table (each entry may be a list, consumed in order) and records requests.
class _Backend implements HttpClientAdapter {
  _Backend(this.routes);

  final Map<String, Object> routes;
  final calls = <(String, Object?)>[];

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? s, Future<void>? c) async {
    final key = '${o.method} ${o.path}';
    calls.add((key, o.data));
    var entry = routes[key];
    if (entry is List && entry.isNotEmpty) entry = entry.length > 1 ? entry.removeAt(0) : entry[0];
    final (status, body) = entry is (int, Object) ? entry : (404, {'code': 'not_found'});
    return ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  List<Object?> bodiesFor(String key) => [
    for (final (k, body) in calls)
      if (k == key) body,
  ];

  @override
  void close({bool force = false}) {}
}

class _FakeSheet implements PaymentSheet {
  _FakeSheet(this.outcomes);

  final List<PaymentOutcome> outcomes;
  final opened = <PaymentParams>[];

  @override
  Future<PaymentOutcome> open(
    PaymentParams params, {
    required String storeName,
    required String description,
    String email = '',
  }) async {
    opened.add(params);
    return outcomes.removeAt(0);
  }
}

const _bootstrap = {
  'tenant': {
    'id': 't1',
    'slug': 'demo',
    'name': 'Demo Store',
    'currency': 'INR',
    'locale': 'en',
    'timezone': 'Asia/Kolkata',
  },
  'branding': {
    'store_name': 'Demo Store',
    'logo_url': null,
    'primary_color': '#0055ff',
    'secondary_color': '#f59e0b',
  },
  'modules': ['core'],
};

const _user = {
  'id': 'u1',
  'email': 'shopper@example.com',
  'first_name': 'Asha',
  'last_name': '',
  'phone': '',
  'principal_type': 'customer',
  'email_verified': true,
  'created_at': '2026-11-29T00:00:00Z',
};

const _cart = {
  'lines': [
    {
      'id': 'l1',
      'variant': 'v1',
      'product_slug': 'mug',
      'product_name': 'Mug',
      'variant_label': '',
      'sku': 'MUG',
      'unit_price': '500.00',
      'quantity': 1,
      'line_total': '500.00',
      'status': 'ok',
      'customization': [
        {'label': 'Name', 'value': 'ASHA'},
      ],
      'image_url': null,
    },
  ],
  'subtotal': '500.00',
  'shipping_total': '0.00',
  'total': '500.00',
  'problems': [],
  'item_count': 1,
};

const _address = {
  'id': 'a1',
  'full_name': 'Asha Rao',
  'phone': '+919876543210',
  'line1': '12 MG Road',
  'city': 'Bengaluru',
  'state': 'Karnataka',
  'postal_code': '560001',
  'is_default_shipping': true,
};

Map<String, Object?> _order({bool paid = false}) => {
  'id': 'o1',
  'number': 'ORD-0001',
  'status': paid ? 'confirmed' : 'pending_payment',
  'status_label': paid ? 'Confirmed' : 'Awaiting payment',
  'payment_method': 'razorpay',
  'payment_status': paid ? 'paid' : 'pending',
  'payment_status_label': paid ? 'Paid' : 'Pending',
  'total': '500.00',
  'currency': 'INR',
  'created_at': '2026-12-15T10:00:00Z',
  'can_cancel': !paid,
  'lines': [
    {
      'quantity': 1,
      'product_name': 'Mug',
      'line_total': '500.00',
      'customization': [
        {'label': 'Name', 'value': 'ASHA'},
      ],
    },
  ],
  'events': <Object>[],
};

Map<String, Object?> _params({bool simulated = false}) => {
  'key_id': 'rzp_test_x',
  'order_id': 'order_abc',
  'amount': 50000,
  'currency': 'INR',
  'simulated': simulated,
  'expires_at': null,
};

const _proof = {
  'razorpay_order_id': 'order_abc',
  'razorpay_payment_id': 'pay_1',
  'razorpay_signature': 'sig',
};

Map<String, Object> _routes(Map<String, Object> extra) => {
  'GET /api/v1/store/bootstrap': (200, _bootstrap),
  'GET /api/v1/store/auth/me': (200, {'user': _user}),
  'GET /api/v1/store/account/wishlist': (200, <Object>[]),
  'GET /api/v1/store/cart': (200, _cart),
  'GET /api/v1/store/account/addresses': (200, [_address]),
  'GET /api/v1/store/checkout/options': (
    200,
    {'cod_available': true, 'online_available': true, 'simulator': false, 'cod_max_amount': null},
  ),
  'GET /api/v1/store/account/orders': (
    200,
    {
      'count': 1,
      'next': null,
      'previous': null,
      'results': [_order()],
    },
  ),
  ...extra,
};

Future<void> _start(WidgetTester tester, _Backend backend, PaymentSheet sheet, String path) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final store = InMemoryTokenStore();
  await store.write(const TokenPair(accessToken: 'a', refreshToken: 'r'));
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        tenantConfigProvider.overrideWithValue(config),
        appRealmProvider.overrideWithValue(AppRealm.customer),
        tokenStoreProvider.overrideWithValue(store),
        apiClientProvider.overrideWith(
          (ref) => ApiClient(
            config: config,
            realm: AppRealm.customer,
            tokenStore: store,
            adapter: backend,
          ),
        ),
        paymentSheetProvider.overrideWithValue(sheet),
      ],
      child: const CustomerApp(),
    ),
  );
  await tester.pumpAndSettle();
  GoRouter.of(tester.element(find.byType(Scaffold).first)).push(path);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('pays online at checkout and the server confirms the order', (tester) async {
    final backend = _Backend(
      _routes({
        'POST /api/v1/store/checkout': (201, {'order': _order(), 'payment': _params()}),
        'POST /api/v1/store/account/orders/ORD-0001/verify-payment': (200, _order(paid: true)),
        'GET /api/v1/store/account/orders/ORD-0001': (200, _order(paid: true)),
      }),
    );
    final sheet = _FakeSheet([PaymentSucceeded(PaymentProof.fromJson(_proof))]);
    await _start(tester, backend, sheet, '/checkout');

    expect(find.text('Pay and place order'), findsOneWidget);
    await tester.tap(find.byKey(const Key('place-order')));
    await tester.pumpAndSettle();

    expect(
      backend.bodiesFor('POST /api/v1/store/checkout').single,
      containsPair('payment_method', 'razorpay'),
    );
    expect(sheet.opened.single.orderId, 'order_abc');
    expect(
      backend.bodiesFor('POST /api/v1/store/account/orders/ORD-0001/verify-payment').single,
      _proof,
    );
    expect(find.text('Confirmed'), findsOneWidget);
    expect(find.text('Name: ASHA'), findsOneWidget);
    expect(find.byKey(const Key('pay-now')), findsNothing);
  });

  testWidgets('a cancelled payment leaves the order pending with Pay now', (tester) async {
    final backend = _Backend(
      _routes({
        'POST /api/v1/store/checkout': (201, {'order': _order(), 'payment': _params()}),
        'GET /api/v1/store/account/orders/ORD-0001': [(200, _order()), (200, _order(paid: true))],
        'POST /api/v1/store/account/orders/ORD-0001/pay': (200, _params()),
        'POST /api/v1/store/account/orders/ORD-0001/verify-payment': (200, _order(paid: true)),
      }),
    );
    final sheet = _FakeSheet([
      const PaymentCancelled(),
      PaymentSucceeded(PaymentProof.fromJson(_proof)),
    ]);
    await _start(tester, backend, sheet, '/checkout');

    await tester.tap(find.byKey(const Key('place-order')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Payment cancelled'), findsOneWidget);
    expect(backend.bodiesFor('POST /api/v1/store/account/orders/ORD-0001/verify-payment'), isEmpty);
    expect(find.text('Awaiting payment'), findsOneWidget);

    await tester.tap(find.byKey(const Key('pay-now')));
    await tester.pumpAndSettle();
    expect(sheet.opened, hasLength(2));
    expect(
      backend.bodiesFor('POST /api/v1/store/account/orders/ORD-0001/verify-payment'),
      hasLength(1),
    );
    expect(find.text('Payment received. Thank you!'), findsOneWidget);
    expect(find.text('Confirmed'), findsOneWidget);
  });

  testWidgets('a failed payment shows the reason and does not verify', (tester) async {
    final backend = _Backend(
      _routes({
        'GET /api/v1/store/account/orders/ORD-0001': (200, _order()),
        'POST /api/v1/store/account/orders/ORD-0001/pay': (200, _params()),
      }),
    );
    final sheet = _FakeSheet([const PaymentFailed('Card declined.')]);
    await _start(tester, backend, sheet, '/orders/ORD-0001');

    await tester.tap(find.byKey(const Key('pay-now')));
    await tester.pumpAndSettle();
    expect(find.text('Card declined.'), findsOneWidget);
    expect(backend.bodiesFor('POST /api/v1/store/account/orders/ORD-0001/verify-payment'), isEmpty);
    expect(find.byKey(const Key('pay-now')), findsOneWidget);
  });

  testWidgets('in simulator mode the backend simulator pays, not the native sheet', (tester) async {
    final backend = _Backend(
      _routes({
        'POST /api/v1/store/checkout': (
          201,
          {'order': _order(), 'payment': _params(simulated: true)},
        ),
        'POST /api/v1/store/account/orders/ORD-0001/simulate-payment': (200, _proof),
        'POST /api/v1/store/account/orders/ORD-0001/verify-payment': (200, _order(paid: true)),
        'GET /api/v1/store/account/orders/ORD-0001': (200, _order(paid: true)),
      }),
    );
    final sheet = _FakeSheet([]);
    await _start(tester, backend, sheet, '/checkout');

    await tester.tap(find.byKey(const Key('place-order')));
    await tester.pumpAndSettle();
    expect(sheet.opened, isEmpty);
    expect(
      backend.bodiesFor('POST /api/v1/store/account/orders/ORD-0001/verify-payment').single,
      _proof,
    );
    expect(find.text('Confirmed'), findsOneWidget);
  });

  testWidgets('cash on delivery is offered only up to the store limit', (tester) async {
    final backend = _Backend(
      _routes({
        'GET /api/v1/store/checkout/options': (
          200,
          {'cod_available': true, 'online_available': false, 'cod_max_amount': '300.00'},
        ),
      }),
    );
    await _start(tester, backend, _FakeSheet([]), '/checkout');
    expect(find.text('No payment method is available for this order.'), findsOneWidget);
    final button = tester.widget<FilledButton>(find.byKey(const Key('place-order')));
    expect(button.onPressed, isNull);
  });

  testWidgets('personalisation is required before adding to the cart', (tester) async {
    const product = {
      'id': 'p1',
      'name': 'Mug',
      'slug': 'mug',
      'brand': '',
      'description': '',
      'media': [],
      'specifications': [],
      'availability': 'in_stock',
      'variant_attributes': [],
      'variants': [
        {
          'id': 'v1',
          'sku': 'MUG',
          'price': '500.00',
          'compare_at_price': null,
          'options': {},
          'is_default': true,
          'image_urls': [],
          'availability': 'in_stock',
        },
      ],
      'is_customizable': true,
      'customization_fields': [
        {'id': 'f1', 'label': 'Name', 'kind': 'text', 'is_required': true, 'max_length': 12},
        {
          'id': 'f2',
          'label': 'Message',
          'kind': 'textarea',
          'is_required': false,
          'max_length': 80,
        },
      ],
    };
    final backend = _Backend(
      _routes({
        'GET /api/v1/store/catalog/products/mug': (200, product),
        'POST /api/v1/store/cart/lines': (201, _cart),
      }),
    );
    await _start(tester, backend, _FakeSheet([]), '/p/mug');

    expect(find.text('Message (optional)'), findsOneWidget);
    await tester.tap(find.byKey(const Key('add-to-cart')));
    await tester.pumpAndSettle();
    expect(find.text('Name is required.'), findsOneWidget);
    expect(backend.bodiesFor('POST /api/v1/store/cart/lines'), isEmpty);

    await tester.enterText(find.byKey(const Key('custom-f1')), ' ASHA ');
    await tester.tap(find.byKey(const Key('add-to-cart')));
    await tester.pumpAndSettle();
    expect(backend.bodiesFor('POST /api/v1/store/cart/lines').single, {
      'variant': 'v1',
      'quantity': 1,
      'customization': {'f1': 'ASHA'},
    });
    expect(find.text('Added to cart'), findsOneWidget);
  });
}
