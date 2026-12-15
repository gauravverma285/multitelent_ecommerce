import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

class _Backend implements HttpClientAdapter {
  _Backend(this.routes);

  final Map<String, (int, Object?)> routes;
  final calls = <(String, Object?)>[];

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? s, Future<void>? c) async {
    final key = '${o.method} ${o.path}';
    calls.add((key, o.data));
    final (status, body) = routes[key] ?? (404, {'code': 'not_found'});
    return ResponseBody.fromString(
      body == null ? '' : jsonEncode(body),
      status,
      headers: {
        if (body != null) Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  List<String> get paths => [for (final (k, _) in calls) k];

  List<Object?> bodiesFor(String key) => [
    for (final (k, body) in calls)
      if (k == key) body,
  ];

  @override
  void close({bool force = false}) {}
}

class _FakeMessaging implements PushMessaging {
  _FakeMessaging({this.allow = true});

  final bool allow;
  final openedCtl = StreamController<PushMessage>.broadcast();
  final foregroundCtl = StreamController<PushMessage>.broadcast();
  final refreshCtl = StreamController<String>.broadcast();

  @override
  Future<bool> requestPermission() async => allow;

  @override
  Future<String?> token() async => 'device-token-1';

  @override
  Stream<String> get tokenRefreshes => refreshCtl.stream;

  @override
  Stream<PushMessage> get opened => openedCtl.stream;

  @override
  Stream<PushMessage> get foreground => foregroundCtl.stream;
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

const _order = {
  'number': 'ORD-0007',
  'status': 'shipped',
  'status_label': 'Shipped',
  'payment_method': 'cod',
  'payment_status': 'cod_pending',
  'payment_status_label': 'To collect on delivery',
  'total': '250.00',
  'created_at': '2026-12-15T10:00:00Z',
  'can_cancel': false,
  'lines': [],
  'events': [],
};

const _devices = 'POST /api/v1/store/account/devices';
const _unregister = 'POST /api/v1/store/account/devices/unregister';
const _prefs = '/api/v1/store/account/notifications';

_Backend _backend() => _Backend({
  'GET /api/v1/store/bootstrap': (200, _bootstrap),
  'GET /api/v1/store/auth/me': (200, {'user': _user}),
  'POST /api/v1/store/auth/logout': (204, null),
  _devices: (204, null),
  _unregister: (204, null),
  'GET $_prefs': (200, {'order_updates': true, 'delivery': true, 'returns': true}),
  'PATCH $_prefs': (200, {'order_updates': true, 'delivery': false, 'returns': true}),
  'GET /api/v1/store/account/orders/ORD-0007': (200, _order),
});

Future<void> _start(
  WidgetTester tester,
  _Backend backend,
  PushMessaging? messaging, {
  bool signedIn = true,
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final store = InMemoryTokenStore();
  if (signedIn) await store.write(const TokenPair(accessToken: 'a', refreshToken: 'r'));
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
        pushMessagingProvider.overrideWithValue(messaging),
      ],
      child: const CustomerApp(),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('registers the device after sign-in and opens tapped orders', (tester) async {
    final backend = _backend();
    final messaging = _FakeMessaging();
    await _start(tester, backend, messaging);

    expect(backend.bodiesFor(_devices), [
      {'token': 'device-token-1', 'platform': 'android'},
    ]);

    messaging.refreshCtl.add('device-token-2');
    await tester.pumpAndSettle();
    expect(backend.bodiesFor(_devices).last, {'token': 'device-token-2', 'platform': 'android'});

    messaging.openedCtl.add(
      const PushMessage(
        body: 'Order ORD-0007 has shipped.',
        data: {'type': 'order', 'number': 'ORD-0007'},
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Order ORD-0007'), findsOneWidget);
    expect(find.text('Shipped'), findsOneWidget);
  });

  testWidgets('a notification while the app is open shows with a View action', (tester) async {
    final backend = _backend();
    final messaging = _FakeMessaging();
    await _start(tester, backend, messaging);

    messaging.foregroundCtl.add(
      const PushMessage(
        title: 'Demo Store',
        body: 'Order ORD-0007 is out for delivery.',
        data: {'type': 'order', 'number': 'ORD-0007'},
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Demo Store: Order ORD-0007 is out for delivery.'), findsOneWidget);
    await tester.tap(find.text('View'));
    await tester.pumpAndSettle();
    expect(find.text('Order ORD-0007'), findsOneWidget);
  });

  testWidgets('signing out removes the device before ending the session', (tester) async {
    final backend = _backend();
    await _start(tester, backend, _FakeMessaging());
    GoRouter.of(tester.element(find.byType(Scaffold).first)).push('/account');
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('account-sign-out')));
    // Sign-out is a chain of requests, not frames: let it finish.
    for (var i = 0; i < 10 && !backend.paths.contains('POST /api/v1/store/auth/logout'); i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
      await tester.pumpAndSettle();
    }
    final paths = backend.paths;
    expect(backend.bodiesFor(_unregister), [
      {'token': 'device-token-1'},
    ]);
    expect(paths.indexOf(_unregister), lessThan(paths.indexOf('POST /api/v1/store/auth/logout')));
  });

  testWidgets('notification settings save each switch', (tester) async {
    final backend = _backend();
    await _start(tester, backend, _FakeMessaging());
    GoRouter.of(tester.element(find.byType(Scaffold).first)).push('/account/notifications');
    await tester.pumpAndSettle();

    expect(find.text('Shipping and delivery'), findsOneWidget);
    expect(find.byKey(const Key('push-unavailable')), findsNothing);
    await tester.tap(find.byKey(const Key('pref-delivery')));
    await tester.pumpAndSettle();
    expect(backend.bodiesFor('PATCH $_prefs'), [
      {'delivery': false},
    ]);
  });

  testWidgets('without Firebase nothing registers and settings explain it', (tester) async {
    final backend = _backend();
    await _start(tester, backend, null);
    expect(backend.bodiesFor(_devices), isEmpty);
    GoRouter.of(tester.element(find.byType(Scaffold).first)).push('/account/notifications');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('push-unavailable')), findsOneWidget);
    expect(find.byKey(const Key('pref-order_updates')), findsOneWidget);
  });

  testWidgets('when notifications are refused no token is sent', (tester) async {
    final backend = _backend();
    await _start(tester, backend, _FakeMessaging(allow: false));
    expect(backend.bodiesFor(_devices), isEmpty);
    GoRouter.of(tester.element(find.byType(Scaffold).first)).push('/account/notifications');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('push-blocked')), findsOneWidget);
  });
}
