import 'package:commerce_core/commerce_core.dart';
import 'package:flutter_test/flutter_test.dart';

import 'core_test.dart' show FakeAdapter;

void main() {
  final config = TenantConfig(tenantHost: 'demo.localhost');

  Future<List<String>> pathsFor(AppRealm realm) async {
    final adapter = FakeAdapter(
      (o) async => (200, o.method == 'POST' ? null : {'seller_orders': true, 'payouts': false}),
    );
    final repo = PushRepository(
      ApiClient(config: config, realm: realm, tokenStore: InMemoryTokenStore(), adapter: adapter),
    );
    await repo.register('tok', 'android');
    await repo.unregister('tok');
    await repo.preferences();
    return [for (final r in adapter.requests) '${r.method} ${r.path}'];
  }

  test('customer and seller apps use their own push endpoints', () async {
    expect(await pathsFor(AppRealm.customer), [
      'POST /api/v1/store/account/devices',
      'POST /api/v1/store/account/devices/unregister',
      'GET /api/v1/store/account/notifications',
    ]);
    expect(await pathsFor(AppRealm.seller), [
      'POST /api/v1/seller/devices',
      'POST /api/v1/seller/devices/unregister',
      'GET /api/v1/seller/notifications',
    ]);
  });

  test('every app has labels for its notification settings', () {
    expect(pushCategoryLabels[AppRealm.customer]!.keys, ['order_updates', 'delivery', 'returns']);
    // Same keys, same order as the seller notifications API.
    expect(pushCategoryLabels[AppRealm.seller]!.keys, [
      'seller_orders',
      'payouts',
      'products',
      'email_seller_orders',
      'email_payouts',
      'email_products',
    ]);
  });
}
