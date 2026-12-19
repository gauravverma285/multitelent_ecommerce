import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

/// Phase 14 in the app: points, referrals, offers and updates, gift cards; against a fake store
/// API that keeps the cart's state like the server does.
class _Store implements HttpClientAdapter {
  _Store({required this.modules});

  final List<String> modules;
  final calls = <(String, Object?)>[];

  bool usingPoints = false;
  bool giftCard = false;
  bool emailOffers = false;
  bool whatsappUpdates = false;

  List<Object?> bodiesFor(String key) => [
    for (final (k, body) in calls)
      if (k == key) body,
  ];

  Map<String, Object?> cart() {
    final points = usingPoints ? 250 : 0;
    final total = 500 - points;
    final card = giftCard ? total : 0;
    return {
      'lines': [
        {
          'id': 'l1',
          'variant': 'v1',
          'product_slug': 'pot',
          'product_name': 'Pot',
          'variant_label': '',
          'sku': 'POT',
          'unit_price': '500.00',
          'quantity': 1,
          'line_total': '500.00',
          'status': 'ok',
          'customization': <Object>[],
          'image_url': null,
        },
      ],
      'subtotal': '500.00',
      'discount_total': '$points.00',
      'points_discount': '$points.00',
      'shipping_discount': '0.00',
      'shipping_total': '0.00',
      'coupon': null,
      'coupon_code': '',
      'coupon_problem': '',
      'points': {
        'available': 300,
        'usable': 250,
        'value': '250.00',
        'min_points': 100,
        'problem': '',
        'using': usingPoints,
      },
      'total': '$total.00',
      'gift_cards': [
        if (giftCard)
          {
            'id': '00000000-0000-0000-0000-0000000000c1',
            'last4': 'WXYZ',
            'balance': '700.00',
            'applied': '$card.00',
            'expires_on': '2027-12-31',
            'problem': '',
          },
      ],
      'gift_card_total': '$card.00',
      'amount_due': '${total - card}.00',
      'deposit_now': null,
      'problems': <Object>[],
      'item_count': 1,
    };
  }

  (int, Object) answer(String key, Object? data) {
    final body = data is String ? jsonDecode(data) : data;
    switch (key) {
      case 'GET /api/v1/store/bootstrap':
        return (200, _bootstrap(modules));
      case 'GET /api/v1/store/auth/me':
        return (200, {'user': _user});
      case 'GET /api/v1/store/account/wishlist':
        return (200, <Object>[]);
      case 'GET /api/v1/store/cart':
        return (200, cart());
      case 'PUT /api/v1/store/cart/points':
        usingPoints = (body as Map)['use'] == true;
        return (200, cart());
      case 'POST /api/v1/store/cart/gift-cards':
        if ((body as Map)['code'] != 'ABCD-EFGH-JKLM-WXYZ') {
          return (
            400,
            {
              'code': 'validation_error',
              'detail': 'One or more fields are invalid.',
              'fields': {
                'code': ['This gift card code is not valid.'],
              },
            },
          );
        }
        giftCard = true;
        return (200, cart());
      case 'GET /api/v1/store/account/addresses':
        return (200, [_address]);
      case 'GET /api/v1/store/checkout/options':
        return (
          200,
          {
            'cod_available': true,
            'online_available': true,
            'simulator': false,
            'cod_max_amount': null,
            'gift_cards': modules.contains(giftCardsModule),
          },
        );
      case 'POST /api/v1/store/checkout':
        return (201, {'order': _order, 'payment': null});
      case 'GET /api/v1/store/account/orders':
        return (
          200,
          {
            'count': 1,
            'next': null,
            'previous': null,
            'results': [_order],
          },
        );
      case 'GET /api/v1/store/account/orders/ORD-0001':
        return (200, _order);
      case 'GET /api/v1/store/loyalty':
        return (200, _loyalty);
      case 'GET /api/v1/store/referrals':
        return (200, _referrals);
      case 'GET /api/v1/store/account/marketing':
        return (200, _marketing(emailOffers));
      case 'PATCH /api/v1/store/account/marketing':
        emailOffers = (body as Map)['email'] == true;
        return (200, _marketing(emailOffers));
      case 'GET /api/v1/store/account/whatsapp':
        return (200, {'offered': true, 'opted_in': whatsappUpdates, 'phone': '+919876543210'});
      case 'PATCH /api/v1/store/account/whatsapp':
        whatsappUpdates = (body as Map)['opted_in'] == true;
        return (200, {'offered': true, 'opted_in': whatsappUpdates, 'phone': body['phone']});
      case 'POST /api/v1/store/gift-cards/balance':
        return (
          200,
          {
            'last4': 'WXYZ',
            'balance': '700.00',
            'currency': 'INR',
            'expires_on': '2027-12-31',
            'status': 'active',
            'problem': '',
          },
        );
    }
    return (404, {'code': 'not_found', 'detail': 'Not found.'});
  }

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? s, Future<void>? c) async {
    final key = '${o.method} ${o.path}';
    calls.add((key, o.data));
    final (status, body) = answer(key, o.data);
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

Map<String, Object?> _bootstrap(List<String> modules) => {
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
  'modules': ['core', ...modules],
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

const _order = {
  'id': 'o1',
  'number': 'ORD-0001',
  'status': 'confirmed',
  'status_label': 'Confirmed',
  'payment_method': 'gift_card',
  'payment_status': 'paid',
  'payment_status_label': 'Paid',
  'total': '250.00',
  'currency': 'INR',
  'created_at': '2026-12-19T10:00:00Z',
  'can_cancel': false,
  'lines': [
    {'quantity': 1, 'product_name': 'Pot', 'line_total': '500.00', 'customization': <Object>[]},
  ],
  'events': <Object>[],
};

const _loyalty = {
  'enabled': true,
  'program': {
    'points_per_100': '2.00',
    'first_order_bonus': 50,
    'signup_bonus': 0,
    'point_value': '1.00',
    'min_redeem_points': 100,
    'max_redeem_percent': 50,
    'expiry_months': 12,
  },
  'account': {
    'balance': 25,
    'pending': 60,
    'value': '25.00',
    'next_expiry_points': 25,
    'next_expiry_at': '2027-12-19T00:00:00Z',
  },
  'entries': [
    {
      'id': '00000000-0000-0000-0000-0000000000e1',
      'kind': 'adjust',
      'kind_label': 'Adjustment',
      'status': 'available',
      'status_label': 'Available',
      'points': 25,
      'order_number': '',
      'note': 'Thank you',
      'created_at': '2026-12-18T10:00:00Z',
    },
    {
      'id': '00000000-0000-0000-0000-0000000000e2',
      'kind': 'earn',
      'kind_label': 'Order',
      'status': 'pending',
      'status_label': 'Pending',
      'points': 10,
      'order_number': 'ORD-0001',
      'note': '',
      'created_at': '2026-12-17T10:00:00Z',
    },
  ],
};

const _referrals = {
  'enabled': true,
  'friend_offer': '10% off their first order',
  'referrer_offer': '₹100 off',
  'min_order_value': '0.00',
  'account': {
    'code': '5R6GXYNW',
    'link_path': '/r/5R6GXYNW',
    'rewarded': 0,
    'referrals': [
      {
        'friend': 'Meera',
        'status': 'signed_up',
        'status_label': 'Signed up, waiting for their first order',
        'reward': '',
        'created_at': '2026-12-18T10:00:00Z',
      },
    ],
  },
};

Map<String, Object?> _marketing(bool email) => {
  'available': true,
  'email': email,
  'email_address': 'shopper@example.com',
  'whatsapp_offered': false,
  'whatsapp': false,
  'whatsapp_number': '',
};

Future<void> _start(WidgetTester tester, _Store store, String path) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final tokens = InMemoryTokenStore();
  await tokens.write(const TokenPair(accessToken: 'a', refreshToken: 'r'));
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        tenantConfigProvider.overrideWithValue(config),
        appRealmProvider.overrideWithValue(AppRealm.customer),
        tokenStoreProvider.overrideWithValue(tokens),
        apiClientProvider.overrideWith(
          (ref) => ApiClient(
            config: config,
            realm: AppRealm.customer,
            tokenStore: tokens,
            adapter: store,
          ),
        ),
      ],
      child: const CustomerApp(),
    ),
  );
  await tester.pumpAndSettle();
  GoRouter.of(tester.element(find.byType(Scaffold).first)).push(path);
  await tester.pumpAndSettle();
}

const _all = [loyaltyModule, referralsModule, giftCardsModule, campaignsModule, whatsappModule];

void main() {
  testWidgets('the account shows Phase 14 entries only for modules the store runs', (tester) async {
    final off = _Store(modules: const []);
    await _start(tester, off, '/account');
    for (final k in ['points', 'referrals', 'gift-balance', 'offers']) {
      expect(find.byKey(Key('account-$k')), findsNothing);
    }
    expect(off.calls.where((c) => c.$1.contains('loyalty') || c.$1.contains('referrals')), isEmpty);
  });

  testWidgets('points: balance, pending, expiry and history', (tester) async {
    await _start(tester, _Store(modules: _all), '/account');
    await tester.tap(find.byKey(const Key('account-points')));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<Text>(
            find.descendant(of: find.byKey(const Key('points-balance')), matching: find.text('25')),
          )
          .data,
      '25',
    );
    expect(
      find.descendant(of: find.byKey(const Key('points-pending')), matching: find.text('60')),
      findsOneWidget,
    );
    expect(find.text('Worth ₹25.00 off your next order.'), findsOneWidget);
    expect(find.text('25 points expire on 19 Dec 2027.'), findsOneWidget);
    expect(find.text('Thank you'), findsOneWidget);
    expect(find.text('+10'), findsOneWidget);
    expect(find.textContaining('Order ORD-0001'), findsOneWidget);
  });

  testWidgets('invite friends: code, link with the store address and friends', (tester) async {
    await _start(tester, _Store(modules: _all), '/account/referrals');
    expect(find.text('5R6GXYNW'), findsOneWidget);
    expect(find.text('https://demo.localhost/r/5R6GXYNW'), findsOneWidget);
    expect(find.textContaining('Friends who join with your link get 10% off'), findsOneWidget);
    expect(find.text('Meera'), findsOneWidget);
    expect(find.byKey(const Key('referral-share')), findsOneWidget);
  });

  testWidgets('offers and WhatsApp order updates are separate switches', (tester) async {
    final store = _Store(modules: _all);
    await _start(tester, store, '/account/offers');
    expect(find.text('Email me offers'), findsOneWidget);
    expect(find.text('To shopper@example.com'), findsOneWidget);
    expect(find.text('WhatsApp me offers'), findsNothing); // the store does not offer it

    await tester.tap(find.byKey(const Key('offers-email')));
    await tester.pumpAndSettle();
    expect(store.bodiesFor('PATCH /api/v1/store/account/marketing').single, {'email': true});
    expect(tester.widget<SwitchListTile>(find.byKey(const Key('offers-email'))).value, isTrue);

    await tester.tap(find.byKey(const Key('updates-whatsapp')));
    await tester.pumpAndSettle();
    expect(store.bodiesFor('PATCH /api/v1/store/account/whatsapp').single, {
      'opted_in': true,
      'phone': '+919876543210',
    });
    expect(tester.widget<SwitchListTile>(find.byKey(const Key('updates-whatsapp'))).value, isTrue);
    expect(store.emailOffers, isTrue, reason: 'order updates do not change offers');
  });

  testWidgets('gift card balance check', (tester) async {
    final store = _Store(modules: _all);
    await _start(tester, store, '/gift-card-balance');
    await tester.enterText(find.byKey(const Key('gift-balance-code')), ' abcd efgh ');
    await tester.tap(find.byKey(const Key('gift-balance-check')));
    await tester.pumpAndSettle();
    expect(store.bodiesFor('POST /api/v1/store/gift-cards/balance').single, {'code': 'abcd efgh'});
    expect(find.text('Card ending WXYZ'), findsOneWidget);
    expect(find.text('₹700.00'), findsOneWidget);
    expect(find.text('Use it by 31 Dec 2027.'), findsOneWidget);
  });

  testWidgets('checkout: points, then a gift card that pays the rest', (tester) async {
    final store = _Store(modules: _all);
    await _start(tester, store, '/checkout');
    expect(find.text('Use 250 points (₹250.00 off)'), findsOneWidget);
    expect(find.byKey(const Key('pay-online')), findsOneWidget);

    await tester.tap(find.byKey(const Key('points-use')));
    await tester.pumpAndSettle();
    expect(store.bodiesFor('PUT /api/v1/store/cart/points').single, {'use': true});
    expect(find.byKey(const Key('points-discount')), findsOneWidget);

    await tester.enterText(find.byKey(const Key('gift-card-code')), 'WRONG');
    await tester.tap(find.byKey(const Key('gift-card-apply')));
    await tester.pumpAndSettle();
    expect(find.text('This gift card code is not valid.'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('gift-card-code')), 'ABCD-EFGH-JKLM-WXYZ');
    await tester.tap(find.byKey(const Key('gift-card-apply')));
    await tester.pumpAndSettle();
    expect(find.text('Gift card •••• WXYZ'), findsOneWidget);
    expect(find.byKey(const Key('paid-by-gift-card')), findsOneWidget);
    expect(find.byKey(const Key('pay-online')), findsNothing);
    expect(
      find.descendant(of: find.byKey(const Key('amount-due')), matching: find.text('₹0.00')),
      findsOneWidget,
    );

    await tester.ensureVisible(find.byKey(const Key('place-order')));
    await tester.tap(find.byKey(const Key('place-order')));
    await tester.pumpAndSettle();
    expect(
      store.bodiesFor('POST /api/v1/store/checkout').single,
      containsPair('payment_method', 'gift_card'),
    );
  });
}
