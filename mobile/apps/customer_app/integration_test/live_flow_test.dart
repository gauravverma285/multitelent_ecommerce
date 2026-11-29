// On-device test against a LIVE backend (not mocked).
//
//   adb reverse tcp:8000 tcp:8000
//   flutter test integration_test -d <device-id> --dart-define-from-file=tenants/device.json
//
// Requires the backend seeded with `seed_dev` (stores "demo" and "other").
import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/app.dart';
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
  throw TestFailure('Timed out waiting for $finder');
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

  testWidgets('loads tenant branding from the live API', (tester) async {
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, find.text('Welcome to Demo Store'));
    expect(find.text('Demo Store'), findsWidgets);
  });

  testWidgets('register -> account -> sign out -> sign in, tokens in secure storage', (
    tester,
  ) async {
    final email = 'device+${DateTime.now().millisecondsSinceEpoch}@example.com';
    await tester.pumpWidget(_app(config));
    await _pumpUntil(tester, find.text('Create account'));

    await tester.tap(find.widgetWithText(FilledButton, 'Create account'));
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

    await tester.tap(find.byKey(const Key('account-sign-out')));
    await _pumpUntil(tester, find.text('Welcome to Demo Store'));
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
    await tester.enterText(find.byKey(const Key('login-email')), 'owner@demo.test');
    await tester.enterText(find.byKey(const Key('login-password')), 'definitely-wrong');
    await tester.tap(find.byKey(const Key('login-submit')));
    // Store owners are staff, not customers: the customer realm must reject them.
    await _pumpUntil(tester, find.text('Invalid email or password.'));
  });
}
