import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Scripted HTTP adapter: maps "METHOD path" to a handler.
class FakeAdapter implements HttpClientAdapter {
  FakeAdapter(this.handler);

  final Future<(int, Object?)> Function(RequestOptions options) handler;
  final List<RequestOptions> requests = [];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    final (status, body) = await handler(options);
    return ResponseBody.fromString(
      body == null ? '' : jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

Map<String, dynamic> _user() => {
  'id': '0190f2c4-0000-7000-8000-000000000001',
  'email': 'shopper@example.com',
  'first_name': 'Asha',
  'last_name': '',
  'phone': '',
  'principal_type': 'customer',
  'email_verified': false,
  'created_at': '2026-11-29T00:00:00Z',
};

void main() {
  catalogUnitTests();
  final config = TenantConfig(
    tenantHost: 'demo.localhost',
    apiBaseUrl: Uri.parse('http://10.0.2.2:8000'),
  );

  group('TenantConfig', () {
    test('defaults the API origin to the tenant host over HTTPS', () {
      final c = TenantConfig(tenantHost: 'shop.example.com');
      expect(c.apiBaseUrl.toString(), 'https://shop.example.com');
      expect(c.overridesHostHeader, isFalse);
    });

    test('rejects malformed hosts', () {
      expect(() => TenantConfig(tenantHost: 'bad host/'), throwsArgumentError);
    });

    test('sends the tenant Host header when the API origin differs', () {
      final client = ApiClient(
        config: config,
        realm: AppRealm.customer,
        tokenStore: InMemoryTokenStore(),
      );
      expect(client.dio.options.headers['Host'], 'demo.localhost');
    });
  });

  group('AuthRepository', () {
    test('login stores tokens and me() sends the bearer token', () async {
      final store = InMemoryTokenStore();
      final adapter = FakeAdapter((o) async {
        if (o.path.endsWith('/auth/login')) {
          expect((o.data as Map)['token_transport'], 'body');
          return (
            200,
            {
              'access_token': 'a1',
              'refresh_token': 'r1',
              'user': _user(),
              'token_type': 'Bearer',
              'expires_in': 600,
            },
          );
        }
        expect(o.headers['Authorization'], 'Bearer a1');
        return (
          200,
          {'user': _user(), 'tenant': null, 'permissions': <String>[], 'modules': <String>[]},
        );
      });
      final repo = AuthRepository(
        ApiClient(config: config, realm: AppRealm.customer, tokenStore: store, adapter: adapter),
      );
      final user = await repo.login(email: 'shopper@example.com', password: 'x');
      expect(user.displayName, 'Asha');
      expect((await store.read())!.refreshToken, 'r1');
      expect((await repo.me()).email, 'shopper@example.com');
      expect(adapter.requests.first.path, '/api/v1/store/auth/login');
    });

    test('maps the backend error envelope to ApiException', () async {
      final adapter = FakeAdapter(
        (o) async => (
          401,
          {
            'code': 'invalid_credentials',
            'detail': 'Invalid email or password.',
            'fields': {},
            'request_id': 'rid',
          },
        ),
      );
      final repo = AuthRepository(
        ApiClient(
          config: config,
          realm: AppRealm.customer,
          tokenStore: InMemoryTokenStore(),
          adapter: adapter,
        ),
      );
      await expectLater(
        repo.login(email: 'a@b.co', password: 'x'),
        throwsA(
          isA<ApiException>()
              .having((e) => e.code, 'code', 'invalid_credentials')
              .having((e) => e.requestId, 'requestId', 'rid'),
        ),
      );
    });

    test('logout clears tokens even when the server is unreachable', () async {
      final store = InMemoryTokenStore()
        ..write(const TokenPair(accessToken: 'a', refreshToken: 'r'));
      final adapter = FakeAdapter(
        (o) async => throw DioException.connectionError(requestOptions: o, reason: 'offline'),
      );
      final repo = AuthRepository(
        ApiClient(config: config, realm: AppRealm.customer, tokenStore: store, adapter: adapter),
      );
      await repo.logout();
      expect(await store.read(), isNull);
    });
  });

  group('AuthInterceptor', () {
    test('concurrent 401s trigger exactly one refresh, then retry', () async {
      final store = InMemoryTokenStore()
        ..write(const TokenPair(accessToken: 'old', refreshToken: 'r-old'));
      var refreshCalls = 0;
      final adapter = FakeAdapter((o) async {
        if (o.path.endsWith('/auth/refresh')) {
          refreshCalls++;
          expect((o.data as Map)['refresh_token'], 'r-old');
          await Future<void>.delayed(const Duration(milliseconds: 20));
          return (
            200,
            {
              'access_token': 'new',
              'refresh_token': 'r-new',
              'user': _user(),
              'token_type': 'Bearer',
              'expires_in': 600,
            },
          );
        }
        if (o.headers['Authorization'] == 'Bearer new') return (200, {'ok': true});
        return (401, {'code': 'token_expired', 'detail': 'expired', 'fields': {}});
      });
      final client = ApiClient(
        config: config,
        realm: AppRealm.customer,
        tokenStore: store,
        adapter: adapter,
      );
      final results = await Future.wait([
        client.dio.get<Map<String, dynamic>>('/api/v1/store/orders'),
        client.dio.get<Map<String, dynamic>>('/api/v1/store/wishlist'),
        client.dio.get<Map<String, dynamic>>('/api/v1/store/addresses'),
      ]);
      expect(results.every((r) => r.data!['ok'] == true), isTrue);
      expect(refreshCalls, 1);
      expect((await store.read())!.refreshToken, 'r-new');
    });

    test('failed refresh clears the session and notifies', () async {
      final store = InMemoryTokenStore()
        ..write(const TokenPair(accessToken: 'old', refreshToken: 'r-old'));
      var expired = 0;
      final adapter = FakeAdapter(
        (o) async => (401, {'code': 'refresh_revoked', 'detail': 'x', 'fields': {}}),
      );
      final client = ApiClient(
        config: config,
        realm: AppRealm.customer,
        tokenStore: store,
        adapter: adapter,
        onSessionExpired: () => expired++,
      );
      await expectLater(client.dio.get<void>('/api/v1/store/orders'), throwsA(isA<DioException>()));
      expect(await store.read(), isNull);
      expect(expired, 1);
    });

    test('auth endpoints are never refreshed', () async {
      final store = InMemoryTokenStore()
        ..write(const TokenPair(accessToken: 'old', refreshToken: 'r'));
      final adapter = FakeAdapter(
        (o) async => (401, {'code': 'invalid_credentials', 'detail': 'x', 'fields': {}}),
      );
      final client = ApiClient(
        config: config,
        realm: AppRealm.customer,
        tokenStore: store,
        adapter: adapter,
      );
      await expectLater(
        client.dio.post<void>('/api/v1/store/auth/login'),
        throwsA(isA<DioException>()),
      );
      expect(adapter.requests, hasLength(1));
    });
  });

  group('theme', () {
    test('parses safe hex colours only', () {
      expect(parseHexColor('#fff', Colors.black), const Color(0xFFFFFFFF));
      expect(parseHexColor('#111827', Colors.black), const Color(0xFF111827));
      expect(parseHexColor('red', Colors.black), Colors.black);
    });

    test('builds a theme from branding', () {
      final theme = buildTenantTheme(
        const StoreBranding(storeName: 'Demo', primaryColor: '#0055ff', secondaryColor: '#ffaa00'),
      );
      expect(theme.colorScheme.primary, const Color(0xFF0055FF));
    });

    test('parses the bootstrap payload', () {
      final b = StoreBootstrap.fromJson({
        'tenant': {
          'id': 't1',
          'slug': 'demo',
          'name': 'Demo',
          'currency': 'INR',
          'locale': 'en',
          'timezone': 'Asia/Kolkata',
        },
        'branding': {
          'store_name': 'Demo',
          'logo_url': null,
          'primary_color': '#111827',
          'secondary_color': '#f59e0b',
        },
        'modules': ['core'],
      });
      expect(b.hasModule('core'), isTrue);
      expect(b.hasModule('multivendor'), isFalse);
    });
  });
}

void catalogUnitTests() {
  group('catalog', () {
    test('section product queries match the web renderer', () {
      PageSection s(String type, Map<String, dynamic> settings) =>
          PageSection(id: 's', type: type, settings: settings);
      expect(
        s('featured_products', {'limit': 4, 'products': 'Mug, tea-set, bad slug!'}).productQuery(),
        {'page_size': '4', 'slugs': 'mug,tea-set'},
      );
      expect(s('new_arrivals', {'limit': 6, 'category': 'kitchen'}).productQuery(), {
        'page_size': '6',
        'category': 'kitchen',
        'sort': 'newest',
      });
      // Best sellers: ranked by units sold (Phase 12), the same query as the web.
      expect(s('best_sellers', {}).productQuery(), {'page_size': '8', 'sort': 'best_selling'});
      expect(s('product_carousel', {'source': 'best_sellers'}).productQuery(), {
        'page_size': '10',
        'sort': 'best_selling',
      });
      expect(s('product_carousel', {'limit': 30}).productQuery(), {
        'page_size': '24',
        'sort': 'newest',
      });
      expect(s('image_slider', {}).productQuery(), isNull);
    });

    test('sections read nested blocks and repeated items defensively', () {
      final s = PageSection.fromJson({
        'id': 's1',
        'type': 'columns',
        'settings': {
          'count': '3',
          'autoplay': false,
          'slides': [
            {'heading': 'A', 'rating': 4},
            'junk',
            {'heading': 'B'},
          ],
        },
        'blocks': [
          {
            'id': 'b1',
            'type': 'text',
            'settings': {'heading': 'Hi'},
          },
          {'id': 'b2'}, // no type: skipped
          'junk',
        ],
      });
      expect(s.number('count', 2), 3);
      expect(s.number('missing', 2), 2);
      expect(s.flag('autoplay', fallback: true), isFalse);
      expect(s.flag('missing', fallback: true), isTrue);
      expect([for (final i in s.items('slides')) i.text('heading')], ['A', 'B']);
      expect(s.items('slides').first.number('rating', 5), 4);
      expect(s.items('nothing'), isEmpty);
      expect([for (final b in s.blocks) '${b.type}:${b.text('heading')}'], ['text:Hi']);
    });

    test('video links are parsed like the web and anything else is refused', () {
      String? watch(String v) => VideoLink.parse(v)?.watchUrl.toString();
      expect(watch('youtube:dQw4w9WgXcQ'), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');
      expect(watch('https://youtu.be/dQw4w9WgXcQ'), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');
      expect(
        watch('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3'),
        'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      );
      expect(
        watch('https://www.youtube.com/shorts/dQw4w9WgXcQ'),
        'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      );
      expect(watch('https://vimeo.com/76979871'), 'https://vimeo.com/76979871');
      expect(watch('mp4:https://cdn.example.com/a.mp4'), 'https://cdn.example.com/a.mp4');
      expect(
        VideoLink.parse('youtube:dQw4w9WgXcQ')!.thumbnailUrl,
        'https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg',
      );
      expect(VideoLink.parse('vimeo:76979871')!.thumbnailUrl, isNull);
      for (final bad in [
        '',
        'youtube:short',
        'vimeo:abc',
        'mp4:http://insecure.example.com/a.mp4',
        'http://example.com/a.mp4',
        'javascript:alert(1)',
        'https://example.com/page',
      ]) {
        expect(VideoLink.parse(bad), isNull, reason: bad);
      }
    });

    test('prices use Indian digit grouping', () {
      expect(formatPrice('1234567.5', 'INR'), '₹12,34,567.50');
      expect(formatPrice('999', 'INR'), '₹999.00');
      expect(formatPrice('10', 'USD'), 'USD 10.00');
      expect(formatPrice(null, 'INR'), '');
    });

    test('variant matching and default selection', () {
      final p = ProductDetail.fromJson({
        'id': 'p',
        'name': 'P',
        'slug': 'p',
        'media': [],
        'specifications': [],
        'availability': 'in_stock',
        'variant_attributes': [
          {
            'code': 'c',
            'name': 'C',
            'options': [
              {'value': 'r', 'label': 'R'},
              {'value': 'b', 'label': 'B'},
            ],
          },
        ],
        'variants': [
          {
            'id': '1',
            'sku': 'A',
            'price': '1',
            'options': {'c': 'r'},
            'is_default': true,
            'availability': 'out_of_stock',
          },
          {
            'id': '2',
            'sku': 'B',
            'price': '2',
            'options': {'c': 'b'},
            'is_default': false,
            'availability': 'in_stock',
          },
        ],
      });
      expect(p.initialSelection(), {'c': 'b'}); // default is sold out: start at a sellable one
      expect(p.variantFor({'c': 'r'})?.sku, 'A');
      expect(p.variantFor({'c': 'x'}), isNull);
    });
  });
}
