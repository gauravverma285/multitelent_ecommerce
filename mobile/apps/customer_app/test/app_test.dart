import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

class _FakeAdapter implements HttpClientAdapter {
  _FakeAdapter(this.routes);

  final Map<String, (int, Object)> routes;

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? s, Future<void>? c) async {
    final (status, body) = routes['${o.method} ${o.path}'] ?? (404, {'code': 'not_found'});
    return ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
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

Widget _app(Map<String, (int, Object)> routes, {RecentViewStore? recent}) {
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final store = InMemoryTokenStore();
  return ProviderScope(
    overrides: [
      tenantConfigProvider.overrideWithValue(config),
      appRealmProvider.overrideWithValue(AppRealm.customer),
      tokenStoreProvider.overrideWithValue(store),
      recentViewStoreProvider.overrideWithValue(recent ?? InMemoryRecentViewStore()),
      apiClientProvider.overrideWith(
        (ref) => ApiClient(
          config: config,
          realm: AppRealm.customer,
          tokenStore: store,
          adapter: _FakeAdapter(routes),
        ),
      ),
    ],
    child: const CustomerApp(),
  );
}

void main() {
  catalogTests();
  orderTests();
  testWidgets('renders tenant branding from the bootstrap', (tester) async {
    await tester.pumpWidget(_app({'GET /api/v1/store/bootstrap': (200, _bootstrap)}));
    await tester.pumpAndSettle();
    expect(find.text('Welcome to Demo Store'), findsOneWidget);
    final theme = Theme.of(tester.element(find.byType(Scaffold).first));
    expect(theme.colorScheme.primary, const Color(0xFF0055FF));
  });

  testWidgets('shows an unavailable message for suspended stores', (tester) async {
    await tester.pumpWidget(
      _app({
        'GET /api/v1/store/bootstrap': (403, {'code': 'tenant_unavailable', 'detail': 'x'}),
      }),
    );
    await tester.pumpAndSettle();
    expect(find.text('This store is currently unavailable.'), findsOneWidget);
  });

  testWidgets('signs in and lands on the account screen', (tester) async {
    final user = {
      'id': 'u1',
      'email': 'shopper@example.com',
      'first_name': 'Asha',
      'last_name': '',
      'phone': '',
      'principal_type': 'customer',
      'email_verified': true,
      'created_at': '2026-11-29T00:00:00Z',
    };
    await tester.pumpWidget(
      _app({
        'GET /api/v1/store/bootstrap': (200, _bootstrap),
        'POST /api/v1/store/auth/login': (
          200,
          {
            'access_token': 'a',
            'refresh_token': 'r',
            'token_type': 'Bearer',
            'expires_in': 600,
            'user': user,
          },
        ),
      }),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Sign in'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('login-email')), 'shopper@example.com');
    await tester.enterText(find.byKey(const Key('login-password')), 'whatever-password');
    await tester.tap(find.byKey(const Key('login-submit')));
    await tester.pumpAndSettle();
    expect(find.text('My account'), findsOneWidget);
    expect(find.text('Asha'), findsOneWidget);
  });

  testWidgets('deletes the account with the password and signs out', (tester) async {
    await _signInAndOpenDelete(tester, (204, ''));
    expect(find.byKey(const Key('delete-submit')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('delete-password')), 'whatever-password');
    await tester.pump();
    // Disabled until the person ticks the confirmation.
    final submit = find.byKey(const Key('delete-submit'));
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);
    await tester.tap(find.byKey(const Key('delete-confirm')));
    await tester.pump();
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(find.text('Your account is deleted.'), findsOneWidget);
    expect(find.text('Welcome to Demo Store'), findsOneWidget);
  });

  testWidgets('a wrong password keeps the account and shows the error', (tester) async {
    await _signInAndOpenDelete(tester, (
      400,
      {'code': 'invalid_credentials', 'detail': 'Password is incorrect.', 'fields': {}},
    ));
    await tester.enterText(find.byKey(const Key('delete-password')), 'wrong');
    await tester.tap(find.byKey(const Key('delete-confirm')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('delete-submit')));
    await tester.pumpAndSettle();
    expect(find.text('Password is incorrect.'), findsOneWidget);
    expect(find.text('Delete account'), findsOneWidget); // still on the screen
  });
}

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

Future<void> _signInAndOpenDelete(WidgetTester tester, (int, Object) deleteResponse) async {
  // A phone-sized screen, tall enough for the account screen's last button.
  tester.view.physicalSize = const Size(800, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    _app({
      'GET /api/v1/store/bootstrap': (200, _bootstrap),
      'POST /api/v1/store/auth/login': (
        200,
        {
          'access_token': 'a',
          'refresh_token': 'r',
          'token_type': 'Bearer',
          'expires_in': 600,
          'user': _user,
        },
      ),
      'POST /api/v1/store/account/delete': deleteResponse,
    }),
  );
  await tester.pumpAndSettle();
  await tester.tap(find.byTooltip('Sign in'));
  await tester.pumpAndSettle();
  await tester.enterText(find.byKey(const Key('login-email')), 'shopper@example.com');
  await tester.enterText(find.byKey(const Key('login-password')), 'whatever-password');
  await tester.tap(find.byKey(const Key('login-submit')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('account-delete')));
  await tester.pumpAndSettle();
}

const _product = {
  'id': 'p1',
  'name': 'Runner',
  'slug': 'runner',
  'brand': 'Acme',
  'description': 'Light shoe.',
  'media': [],
  'specifications': [
    {'code': 'fabric', 'name': 'Fabric', 'value': 'Mesh'},
  ],
  'availability': 'in_stock',
  'available_quantity': null,
  'variant_attributes': [
    {
      'code': 'color',
      'name': 'Colour',
      'type': 'dropdown',
      'options': [
        {'value': 'red', 'label': 'Red', 'swatch': '#ff0000'},
        {'value': 'blue', 'label': 'Blue', 'swatch': '#0000ff'},
      ],
    },
  ],
  'variants': [
    {
      'id': 'v1',
      'sku': 'R-R',
      'price': '1000.00',
      'compare_at_price': null,
      'options': {'color': 'red'},
      'is_default': true,
      'image_urls': [],
      'availability': 'in_stock',
      'available_quantity': null,
    },
    {
      'id': 'v2',
      'sku': 'R-B',
      'price': '1200.00',
      'compare_at_price': null,
      'options': {'color': 'blue'},
      'is_default': false,
      'image_urls': [],
      'availability': 'out_of_stock',
      'available_quantity': null,
    },
  ],
};

const _card = {
  'id': 'p1',
  'name': 'Runner',
  'slug': 'runner',
  'brand': 'Acme',
  'type': 'variable',
  'price_min': '1000.00',
  'price_max': '1200.00',
  'compare_at_price': null,
  'image_url': null,
  'availability': 'in_stock',
};

void catalogTests() {
  testWidgets('home renders builder sections natively and opens a product', (tester) async {
    // A phone-shaped viewport: the square product image fills the width like on a device.
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      _app({
        'GET /api/v1/store/bootstrap': (200, _bootstrap),
        'GET /api/v1/store/pages/home': (
          200,
          {
            'slug': 'home',
            'title': 'Home',
            'seo_title': 'Home',
            'seo_description': '',
            'version': 1,
            'theme': {},
            'content': {
              'sections': [
                {
                  'id': 's_h',
                  'type': 'hero_banner',
                  'settings': {'heading': 'Summer sale'},
                },
                {'id': 's_x', 'type': 'some_future_type', 'settings': {}},
                {
                  'id': 's_f',
                  'type': 'featured_products',
                  'settings': {'heading': 'Picks', 'limit': 4, 'products': 'runner'},
                },
              ],
            },
          },
        ),
        'GET /api/v1/store/catalog/products': (
          200,
          {
            'count': 1,
            'next': null,
            'previous': null,
            'results': [_card],
          },
        ),
        'GET /api/v1/store/catalog/products/runner': (200, _product),
      }),
    );
    await tester.pumpAndSettle();
    expect(find.text('Summer sale'), findsOneWidget);
    expect(find.text('Picks'), findsOneWidget);
    expect(find.text('From ₹1,000.00'), findsOneWidget);
    await tester.tap(find.text('Runner'));
    await tester.pumpAndSettle();
    expect(find.text('₹1,000.00'), findsOneWidget);
    expect(find.text('In stock'), findsOneWidget);
    await tester.tap(find.text('Blue'));
    await tester.pumpAndSettle();
    expect(find.text('₹1,200.00'), findsOneWidget);
    expect(find.text('Out of stock'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('Mesh'),
      300,
      scrollable: find.byType(Scrollable).last,
    );
    expect(find.text('Mesh'), findsOneWidget);
  });

  testWidgets('a guest\'s viewed products are listed and can be cleared', (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    final recent = InMemoryRecentViewStore();
    await tester.pumpWidget(
      _app({
        'GET /api/v1/store/bootstrap': (200, _bootstrap),
        'GET /api/v1/store/pages/home': (404, {'code': 'not_found'}),
        'GET /api/v1/store/catalog/products': (
          200,
          {
            'count': 1,
            'next': null,
            'previous': null,
            'results': [_card],
          },
        ),
        'GET /api/v1/store/catalog/products/runner': (200, _product),
      }, recent: recent),
    );
    await tester.pumpAndSettle();
    final router = GoRouter.of(tester.element(find.byType(Scaffold).first));
    router.push('/p/runner');
    await tester.pumpAndSettle();
    expect(recent.ids, ['p1']);
    // The product being looked at is not repeated in its own strip.
    expect(find.byKey(const Key('recently-viewed')), findsNothing);

    router.push('/account/recently-viewed');
    await tester.pumpAndSettle();
    expect(find.text('Runner'), findsOneWidget);
    await tester.tap(find.byKey(const Key('recent-clear')));
    await tester.pumpAndSettle();
    expect(find.text('Products you look at will appear here.'), findsOneWidget);
    expect(recent.ids, isEmpty);
  });
}

void orderTests() {
  testWidgets('signed-in customer adds to cart and places a cash-on-delivery order', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    const user = {
      'id': 'u1',
      'email': 'shopper@example.com',
      'first_name': 'Asha',
      'last_name': '',
      'phone': '',
      'principal_type': 'customer',
      'email_verified': true,
      'created_at': '2026-11-29T00:00:00Z',
    };
    const cart = {
      'lines': [
        {
          'id': 'l1',
          'variant': 'v1',
          'product_slug': 'runner',
          'product_name': 'Runner',
          'variant_label': 'red',
          'sku': 'R-R',
          'unit_price': '1000.00',
          'quantity': 1,
          'line_total': '1000.00',
          'status': 'ok',
          'customization': [],
          'image_url': null,
        },
      ],
      'subtotal': '1000.00',
      'shipping_total': '0.00',
      'total': '1000.00',
      'problems': [],
      'item_count': 1,
    };
    const order = {
      'id': 'o1',
      'number': 'ORD-0001',
      'status': 'confirmed',
      'status_label': 'Confirmed',
      'payment_method': 'cod',
      'payment_status': 'cod_pending',
      'payment_status_label': 'To collect on delivery',
      'total': '1000.00',
      'currency': 'INR',
      'created_at': '2026-11-30T10:00:00Z',
      'item_count': 1,
      'email': 'shopper@example.com',
      'customer_name': 'Asha',
      'can_cancel': true,
      'lines': [
        {'quantity': 1, 'product_name': 'Runner', 'line_total': '1000.00'},
      ],
      'events': [
        {
          'created_at': '2026-11-30T10:00:00Z',
          'kind': 'status',
          'message': 'Order confirmed (cash on delivery).',
          'is_internal': false,
          'to_status': 'confirmed',
        },
      ],
    };
    await tester.pumpWidget(
      _app({
        'GET /api/v1/store/bootstrap': (200, _bootstrap),
        'POST /api/v1/store/auth/login': (
          200,
          {
            'access_token': 'a',
            'refresh_token': 'r',
            'token_type': 'Bearer',
            'expires_in': 600,
            'user': user,
          },
        ),
        'GET /api/v1/store/catalog/products/runner': (200, _product),
        'GET /api/v1/store/account/wishlist': (200, []),
        'POST /api/v1/store/cart/lines': (201, cart),
        'GET /api/v1/store/cart': (200, cart),
        'GET /api/v1/store/account/addresses': (
          200,
          [
            {
              'id': 'a1',
              'full_name': 'Asha Rao',
              'phone': '+919876543210',
              'line1': '12 MG Road',
              'line2': '',
              'landmark': '',
              'city': 'Bengaluru',
              'state': 'Karnataka',
              'postal_code': '560001',
              'country': 'IN',
              'label': '',
              'is_default_shipping': true,
              'is_default_billing': true,
            },
          ],
        ),
        'GET /api/v1/store/checkout/options': (
          200,
          {'cod_available': true, 'online_available': false, 'simulator': false},
        ),
        'POST /api/v1/store/checkout': (201, {'order': order, 'payment': null}),
        'GET /api/v1/store/account/orders/ORD-0001': (200, order),
        'GET /api/v1/store/account/orders': (
          200,
          {
            'count': 1,
            'next': null,
            'previous': null,
            'results': [order],
          },
        ),
      }),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Sign in'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('login-email')), 'shopper@example.com');
    await tester.enterText(find.byKey(const Key('login-password')), 'whatever-password');
    await tester.tap(find.byKey(const Key('login-submit')));
    await tester.pumpAndSettle();

    GoRouter.of(tester.element(find.byType(Scaffold).first)).push('/p/runner');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('add-to-cart')));
    await tester.pumpAndSettle();
    expect(find.text('Added to cart'), findsOneWidget);
    await tester.tap(find.text('View cart'));
    await tester.pumpAndSettle();
    expect(find.text('Runner'), findsOneWidget);
    expect(find.text('Free'), findsOneWidget);
    await tester.tap(find.text('Checkout'));
    await tester.pumpAndSettle();
    expect(find.text('Asha Rao'), findsOneWidget);
    await tester.tap(find.byKey(const Key('place-order')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('order-status')), findsOneWidget);
    expect(find.text('Confirmed'), findsOneWidget);
    expect(find.text('Order confirmed (cash on delivery).'), findsOneWidget);
  });
}
