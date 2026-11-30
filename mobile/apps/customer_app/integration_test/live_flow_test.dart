// On-device test against a LIVE backend (not mocked).
//
//   adb reverse tcp:8000 tcp:8000
//   flutter test integration_test -d <device-id> --dart-define-from-file=tenants/device.json
//
// Requires the backend seeded with `seed_dev` (stores "demo" and "other").
import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
import 'package:customer_app/screens/catalog_widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

const _password = 'Device-Test-Pass-2026';

Future<void> _pumpUntil(WidgetTester tester, Finder finder, {int seconds = 20}) async {
  final end = DateTime.now().add(Duration(seconds: seconds));
  while (DateTime.now().isBefore(end)) {
    await tester.pump(const Duration(milliseconds: 200));
    if (finder.evaluate().isNotEmpty) return;
  }
  final visible = tester.widgetList<Text>(find.byType(Text)).map((t) => t.data).whereType<String>();
  throw TestFailure('Timed out waiting for $finder. On screen: ${visible.take(30).join(' | ')}');
}

Widget _app(TenantConfig config) => ProviderScope(
  overrides: [
    tenantConfigProvider.overrideWithValue(config),
    appRealmProvider.overrideWithValue(AppRealm.customer),
  ],
  child: const CustomerApp(),
);

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  final config = TenantConfig.fromEnvironment();

  setUp(() async {
    // Start every test signed out (secure storage survives app restarts).
    await SecureTokenStore(tenantHost: config.tenantHost, realm: AppRealm.customer.name).clear();
  });

  // The home screen renders the store's published builder page (or a welcome line when none is
  // published), so the store is recognised by its app bar title.
  final storeTitle = find.descendant(of: find.byType(AppBar), matching: find.text('Demo Store'));

  testWidgets('loads tenant branding from the live API', (tester) async {
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, storeTitle);
    expect(find.byTooltip('Search'), findsOneWidget);
  });

  testWidgets('browse: categories, search and a product page from the live catalog', (
    tester,
  ) async {
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, storeTitle);
    await tester.tap(find.byTooltip('Search'));
    await _pumpUntil(tester, find.byType(TextField));
    // Any product of the demo store: an empty query lists the newest products.
    await tester.enterText(find.byType(TextField), '');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await _pumpUntil(tester, find.byType(ProductTile));
    await tester.tap(find.byType(ProductTile).first);
    await _pumpUntil(tester, find.byKey(const Key('price')));
    expect(find.byKey(const Key('availability')), findsOneWidget);
    expect(find.text('Add to cart (coming soon)'), findsOneWidget);
  });

  testWidgets('register -> account -> sign out -> sign in, tokens in secure storage', (
    tester,
  ) async {
    final email = 'device+${DateTime.now().millisecondsSinceEpoch}@example.com';
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, find.byTooltip('Sign in'));

    await tester.tap(find.byTooltip('Sign in'));
    await _pumpUntil(tester, find.text('Create an account'));
    await tester.tap(find.text('Create an account'));
    await _pumpUntil(tester, find.byKey(const Key('register-email')));
    await tester.enterText(find.byKey(const Key('register-first-name')), 'Device');
    await tester.enterText(find.byKey(const Key('register-email')), email);
    await tester.enterText(find.byKey(const Key('register-password')), _password);
    await tester.tap(find.byKey(const Key('register-submit')));

    await _pumpUntil(tester, find.text('My account'));
    expect(find.text(email), findsOneWidget);
    final stored = await SecureTokenStore(
      tenantHost: config.tenantHost,
      realm: AppRealm.customer.name,
    ).read();
    expect(stored, isNotNull, reason: 'tokens must be persisted in secure storage');

    // Close the keyboard left open by the form and bring the button on screen before tapping.
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.ensureVisible(find.byKey(const Key('account-sign-out')));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byKey(const Key('account-sign-out')));
    await _pumpUntil(tester, storeTitle);
    expect(
      await SecureTokenStore(tenantHost: config.tenantHost, realm: AppRealm.customer.name).read(),
      isNull,
    );

    await tester.tap(find.byTooltip('Sign in'));
    await _pumpUntil(tester, find.byKey(const Key('login-email')));
    await tester.enterText(find.byKey(const Key('login-email')), email);
    await tester.enterText(find.byKey(const Key('login-password')), _password);
    await tester.tap(find.byKey(const Key('login-submit')));
    await _pumpUntil(tester, find.text('My account'));
    expect(find.text('Device'), findsOneWidget);
  });

  testWidgets('wrong password shows the server error', (tester) async {
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, find.byTooltip('Sign in'));
    await tester.tap(find.byTooltip('Sign in'));
    await _pumpUntil(tester, find.byKey(const Key('login-email')));
    // A fresh address each run: repeated wrong passwords for a real account trip the
    // (intended) account lockout and would make the suite fail on re-runs.
    final email = 'nobody+${DateTime.now().millisecondsSinceEpoch}@example.com';
    await tester.enterText(find.byKey(const Key('login-email')), email);
    await tester.enterText(find.byKey(const Key('login-password')), 'definitely-wrong');
    await tester.tap(find.byKey(const Key('login-submit')));
    await _pumpUntil(tester, find.text('Invalid email or password.'));
  });
}
