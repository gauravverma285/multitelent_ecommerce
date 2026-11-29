import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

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

Widget _app(Map<String, (int, Object)> routes) {
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final store = InMemoryTokenStore();
  return ProviderScope(
    overrides: [
      tenantConfigProvider.overrideWithValue(config),
      appRealmProvider.overrideWithValue(AppRealm.customer),
      tokenStoreProvider.overrideWithValue(store),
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
}
