import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'core_test.dart' show FakeAdapter;

void main() {
  test('parses headings, paragraphs and lists like the storefront', () {
    final blocks = parsePolicyText(
      'Intro line one\nline two\n\n# Orders\n\n- first item\n  continues here\n- second\n\n## Small\nText',
    );
    expect(blocks, const [
      PolicyBlock(PolicyBlockType.p, text: 'Intro line one line two'),
      PolicyBlock(PolicyBlockType.h2, text: 'Orders'),
      PolicyBlock(PolicyBlockType.ul, items: ['first item continues here', 'second']),
      PolicyBlock(PolicyBlockType.h3, text: 'Small'),
      PolicyBlock(PolicyBlockType.p, text: 'Text'),
    ]);
  });

  test('links become readable text', () {
    expect(
      policyPlainText('See [our site](https://shop.example).'),
      'See our site (https://shop.example).',
    );
    expect(
      policyPlainText('[Home](/) and [mail](mailto:help@shop.example)'),
      'Home and mail (help@shop.example)',
    );
  });

  test('bootstrap carries the published policies', () {
    final b = StoreBootstrap.fromJson({
      'tenant': {'id': 't', 'slug': 's', 'name': 'S', 'currency': 'INR', 'locale': 'en'},
      'branding': {'store_name': 'S', 'primary_color': '#111827', 'secondary_color': '#f59e0b'},
      'modules': <String>[],
      'policies': [
        {'kind': 'privacy', 'title': 'Privacy policy'},
      ],
    });
    expect(b.policies.single.kind, 'privacy');
    // Older servers without the field still parse.
    final old = StoreBootstrap.fromJson({
      'tenant': {'id': 't', 'slug': 's', 'name': 'S', 'currency': 'INR', 'locale': 'en'},
      'branding': {'store_name': 'S', 'primary_color': '#111827', 'secondary_color': '#f59e0b'},
      'modules': <String>[],
    });
    expect(old.policies, isEmpty);
  });

  testWidgets('policy screen shows the published text and escapes nothing into markup', (
    tester,
  ) async {
    final adapter = FakeAdapter((o) async {
      if (o.path == '/api/v1/store/policies/privacy') {
        return (
          200,
          {
            'kind': 'privacy',
            'title': 'Privacy policy',
            'body': '# What we collect\n\n- Your <b>email</b>\n\nContact [us](mailto:help@shop.example).',
            'updated_at': '2026-12-15T10:00:00Z',
          },
        );
      }
      return (404, {'code': 'not_found', 'detail': 'No such policy.'});
    });
    final client = ApiClient(
      config: TenantConfig(tenantHost: 'demo.localhost'),
      realm: AppRealm.customer,
      tokenStore: InMemoryTokenStore(),
      adapter: adapter,
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [apiClientProvider.overrideWithValue(client)],
        child: const MaterialApp(home: PolicyScreen(kind: 'privacy')),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Privacy policy'), findsOneWidget);
    expect(find.text('What we collect'), findsOneWidget);
    expect(find.text('Your <b>email</b>'), findsOneWidget);
    expect(find.text('Contact us (help@shop.example).'), findsOneWidget);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [apiClientProvider.overrideWithValue(client)],
        child: const MaterialApp(home: PolicyScreen(kind: 'cookies')),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('This policy is not available.'), findsOneWidget);
  });
}
