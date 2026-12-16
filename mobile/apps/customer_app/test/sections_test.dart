import 'dart:convert';
import 'dart:typed_data';

import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/screens/catalog_widgets.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

/// Records requests; answers the newsletter with 202 and anything else with 404.
class _Adapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? s, Future<void>? c) async {
    requests.add(o);
    final ok = o.path == '/api/v1/store/newsletter';
    final email = (o.data is Map) ? (o.data as Map)['email'] : null;
    if (ok && email == 'taken@example.com') {
      return ResponseBody.fromString(
        jsonEncode({
          'detail': 'Invalid.',
          'code': 'invalid',
          'fields': {
            'email': ['Enter a valid email address.'],
          },
        }),
        400,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
    }
    return ResponseBody.fromString(
      ok ? '' : jsonEncode({'code': 'not_found'}),
      ok ? 202 : 404,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

const _card = {
  'id': 'p1',
  'name': 'Clay Mug',
  'slug': 'clay-mug',
  'price_min': '250.00',
  'price_max': '250.00',
  'compare_at_price': null,
  'image_url': null,
  'availability': 'in_stock',
};

PageSection _section(
  String type,
  Map<String, dynamic> settings, [
  List<Object> blocks = const [],
]) => PageSection.fromJson({'id': 's_$type', 'type': type, 'settings': settings, 'blocks': blocks});

Future<_Adapter> _pump(
  WidgetTester tester,
  List<PageSection> sections, {
  List<String>? queries,
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final adapter = _Adapter();
  final config = TenantConfig(tenantHost: 'demo.localhost');
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (_, _) => Scaffold(
          body: ListView(
            children: [
              for (final s in sections)
                if (SectionWidget.supported.contains(s.type)) SectionWidget(section: s),
            ],
          ),
        ),
      ),
      GoRoute(
        path: '/c/:slug',
        builder: (_, state) => Scaffold(body: Text('Category ${state.pathParameters['slug']}')),
      ),
    ],
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        tenantConfigProvider.overrideWithValue(config),
        appRealmProvider.overrideWithValue(AppRealm.customer),
        apiClientProvider.overrideWith(
          (ref) => ApiClient(
            config: config,
            realm: AppRealm.customer,
            tokenStore: InMemoryTokenStore(),
            adapter: adapter,
          ),
        ),
        storeBootstrapProvider.overrideWith(
          (ref) async => const StoreBootstrap(
            tenantId: 't1',
            slug: 'demo',
            name: 'Demo',
            currency: 'INR',
            locale: 'en',
            branding: StoreBranding(
              storeName: 'Demo',
              primaryColor: '#111827',
              secondaryColor: '#f59e0b',
            ),
            modules: {'core'},
          ),
        ),
        productsProvider.overrideWith((ref, key) async {
          queries?.add(key);
          return [ProductCard.fromJson(_card)];
        }),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
  return adapter;
}

/// A widget that gives screen readers [label] (images, star ratings, the play tile).
Finder _label(String label) =>
    find.byWidgetPredicate((w) => w is Semantics && w.properties.label == label);

void main() {
  testWidgets('image slider shows slides, dots and opens an in-app link', (tester) async {
    await _pump(tester, [
      _section('image_slider', {
        'autoplay': false,
        'slides': [
          {
            'image': '',
            'heading': 'Monsoon sale',
            'text': 'Up to 30% off',
            'button_label': 'Shop mugs',
            'button_url': '/c/mugs',
          },
          {'image': '', 'heading': 'New pottery', 'text': ''},
        ],
      }),
    ]);
    expect(find.text('Monsoon sale'), findsOneWidget);
    expect(find.text('Up to 30% off'), findsOneWidget);
    await tester.drag(find.byKey(const Key('image-slider')), const Offset(-900, 0));
    await tester.pumpAndSettle();
    expect(find.text('New pottery'), findsOneWidget);
    await tester.drag(find.byKey(const Key('image-slider')), const Offset(900, 0));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Shop mugs'));
    await tester.pumpAndSettle();
    expect(find.text('Category mugs'), findsOneWidget);
  });

  testWidgets('an autoplaying slider advances by itself', (tester) async {
    await _pump(tester, [
      _section('image_slider', {
        'autoplay': true,
        'interval': 2,
        'slides': [
          {'heading': 'One'},
          {'heading': 'Two'},
        ],
      }),
    ]);
    expect(find.text('One'), findsOneWidget);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text('Two'), findsOneWidget);
  });

  testWidgets('best sellers ask for the best-selling sort', (tester) async {
    final queries = <String>[];
    await _pump(tester, [
      _section('best_sellers', {'heading': 'Best sellers', 'limit': 4}),
    ], queries: queries);
    expect(find.text('Best sellers'), findsOneWidget);
    expect(find.text('Clay Mug'), findsOneWidget);
    expect(queries, ['page_size=4&sort=best_selling']);
  });

  testWidgets('video shows a play tile; unknown links render nothing', (tester) async {
    await _pump(tester, [
      _section('video', {
        'heading': 'How we make it',
        'video': 'youtube:dQw4w9WgXcQ',
        'caption': 'Two minutes',
      }),
      _section('video', {'heading': 'Broken', 'video': 'https://example.com/page'}),
    ]);
    expect(find.text('How we make it'), findsOneWidget);
    expect(find.text('Two minutes'), findsOneWidget);
    expect(find.byKey(const Key('video-play')), findsOneWidget);
    expect(_label('Play video'), findsOneWidget);
    expect(find.text('Broken'), findsNothing);
  });

  testWidgets('testimonials show quotes, names and star ratings', (tester) async {
    await _pump(tester, [
      _section('testimonials', {
        'heading': 'What our customers say',
        'items': [
          {'quote': 'Lovely glaze.', 'author': 'Asha', 'role': 'Bengaluru', 'rating': 4},
          {'quote': '', 'author': 'Empty'}, // no quote: skipped
        ],
      }),
    ]);
    expect(find.text('What our customers say'), findsOneWidget);
    expect(find.text('“Lovely glaze.”'), findsOneWidget);
    expect(find.text('Asha · Bengaluru'), findsOneWidget);
    expect(_label('4 out of 5 stars'), findsOneWidget);
    expect(find.text('Empty'), findsNothing);
  });

  testWidgets('brand logos fall back to names without an image', (tester) async {
    await _pump(tester, [
      _section('brand_logos', {
        'heading': 'As seen in',
        'logos': [
          {'name': 'Craft Weekly', 'image': '', 'url': ''},
          {'name': 'Home Mag', 'image': '/media/home.png', 'url': ''},
        ],
      }),
    ]);
    expect(find.text('As seen in'), findsOneWidget);
    expect(find.text('Craft Weekly'), findsOneWidget);
    expect(_label('Home Mag'), findsOneWidget);
  });

  testWidgets('newsletter validates, subscribes through the store API and thanks', (tester) async {
    final adapter = await _pump(tester, [
      _section('newsletter', {
        'heading': 'Join our newsletter',
        'text': 'News first.',
        'placeholder': 'Email here',
        'button_label': 'Sign me up',
      }),
    ]);
    expect(find.text('Join our newsletter'), findsOneWidget);
    await tester.tap(find.text('Sign me up'));
    await tester.pumpAndSettle();
    expect(find.text('Enter a valid email address.'), findsOneWidget);
    expect(adapter.requests, isEmpty);

    await tester.enterText(find.byKey(const Key('newsletter-email')), 'taken@example.com');
    await tester.tap(find.text('Sign me up'));
    await tester.pumpAndSettle();
    expect(find.text('Enter a valid email address.'), findsOneWidget); // server-side error

    await tester.enterText(find.byKey(const Key('newsletter-email')), 'asha@example.com');
    await tester.tap(find.text('Sign me up'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('newsletter-done')), findsOneWidget);
    expect(adapter.requests.last.path, '/api/v1/store/newsletter');
    expect(adapter.requests.last.data, {'email': 'asha@example.com'});
  });

  testWidgets('columns render text, image and button blocks', (tester) async {
    await _pump(tester, [
      _section(
        'columns',
        {'heading': 'Why us', 'count': '3'},
        [
          {
            'id': 'b1',
            'type': 'text',
            'settings': {'heading': 'Handmade', 'body': 'Every piece by hand.'},
          },
          {
            'id': 'b2',
            'type': 'image',
            'settings': {'image': '/media/kiln.jpg', 'alt': 'Our kiln', 'url': ''},
          },
          {
            'id': 'b3',
            'type': 'button',
            'settings': {'button_label': 'See mugs', 'button_url': '/c/mugs'},
          },
          {'id': 'b4', 'type': 'future_block', 'settings': {}},
        ],
      ),
    ]);
    expect(find.text('Why us'), findsOneWidget);
    expect(find.text('Handmade'), findsOneWidget);
    expect(find.text('Every piece by hand.'), findsOneWidget);
    expect(_label('Our kiln'), findsOneWidget);
    await tester.tap(find.text('See mugs'));
    await tester.pumpAndSettle();
    expect(find.text('Category mugs'), findsOneWidget);
  });

  testWidgets('bento grid sizes tiles and uses their colours', (tester) async {
    await _pump(tester, [
      _section(
        'bento_grid',
        {'eyebrow': 'New', 'heading': 'Collections', 'text': 'Pick a mood.'},
        [
          {
            'id': 't1',
            'type': 'tile',
            'settings': {
              'heading': 'Kitchen',
              'size': 'large',
              'background_color': '#112233',
              'text_color': '#ffffff',
              'label': 'Shop',
              'url': '/c/kitchen',
            },
          },
          {
            'id': 't2',
            'type': 'tile',
            'settings': {'heading': 'Garden', 'size': 'small', 'background_color': 'red'},
          },
        ],
      ),
    ]);
    expect(find.text('NEW'), findsOneWidget);
    expect(find.text('Collections'), findsOneWidget);
    final large = tester.getSize(find.byKey(const Key('bento-0')));
    final small = tester.getSize(find.byKey(const Key('bento-1')));
    expect(large.width, greaterThan(small.width * 1.9));
    expect(large.height, greaterThan(small.height));
    final box = tester.widget<Container>(find.byKey(const Key('bento-0')));
    expect((box.decoration! as BoxDecoration).color, const Color(0xFF112233));
    await tester.tap(find.text('Shop →'));
    await tester.pumpAndSettle();
    expect(find.text('Category kitchen'), findsOneWidget);
  });

  testWidgets('header, navigation, footer and unknown sections are skipped', (tester) async {
    for (final type in ['header', 'navigation', 'footer', 'some_future_type']) {
      expect(SectionWidget.supported.contains(type), isFalse, reason: type);
    }
    await _pump(tester, [
      _section('footer', {'copyright': '© Demo'}),
      _section('some_future_type', {'heading': 'Future'}),
      _section('rich_text', {'heading': 'Still here', 'body': 'Hello'}),
    ]);
    expect(find.text('© Demo'), findsNothing);
    expect(find.text('Future'), findsNothing);
    expect(find.text('Still here'), findsOneWidget);
  });
}
