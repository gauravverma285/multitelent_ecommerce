import 'package:commerce_core/commerce_core.dart';
import 'package:flutter_test/flutter_test.dart';

import 'core_test.dart' show FakeAdapter;

const _a = '0193a3c0-0000-7000-8000-00000000000a';
const _b = '0193a3c0-0000-7000-8000-00000000000b';
const _c = '0193a3c0-0000-7000-8000-00000000000c';

Map<String, dynamic> _card(String id) => {
  'id': id,
  'name': 'P-${id.substring(id.length - 1)}',
  'slug': 'p-${id.substring(id.length - 1)}',
  'price_min': '10.00',
  'price_max': '10.00',
  'availability': 'in_stock',
};

void main() {
  late FakeAdapter adapter;
  late InMemoryRecentViewStore store;
  late RecentlyViewedRepository repo;
  var account = <String>[];

  setUp(() {
    account = [];
    adapter = FakeAdapter((o) async {
      if (o.path.endsWith('/catalog/products')) {
        final ids = (o.queryParameters['ids'] as String).split(',');
        // The API returns its own order; hidden products are missing.
        return (
          200,
          {
            'results': [
              for (final id in ids.reversed)
                if (id != _c) _card(id),
            ],
          },
        );
      }
      if (o.method == 'POST') {
        final sent = [for (final id in (o.data as Map)['products'] as List) '$id'];
        account = [...sent, ...account.where((id) => !sent.contains(id))];
      }
      if (o.method == 'DELETE') {
        account = [];
        return (204, null);
      }
      return (
        200,
        [
          for (final id in account) {'viewed_at': '', 'product': _card(id)},
        ],
      );
    });
    store = InMemoryRecentViewStore();
    repo = RecentlyViewedRepository(
      ApiClient(
        config: TenantConfig(tenantHost: 'demo.localhost'),
        realm: AppRealm.customer,
        tokenStore: InMemoryTokenStore(),
        adapter: adapter,
      ),
      store,
    );
  });

  test('guests keep views on the device, newest first, shown in that order', () async {
    for (final id in [_a, _b, _c, _a]) {
      await repo.record(id, signedIn: false);
    }
    expect(store.ids, [_a, _c, _b]);
    expect(adapter.requests, isEmpty); // nothing leaves the device

    final cards = await repo.list(signedIn: false);
    expect([for (final p in cards) p.id], [_a, _b]); // hidden product skipped, order kept
    expect(adapter.requests.single.queryParameters['ids'], '$_a,$_c,$_b');
  });

  test('the device list moves to the account after sign-in', () async {
    await repo.record(_a, signedIn: false);
    await repo.record(_b, signedIn: false);
    final cards = await repo.list(signedIn: true);
    expect([for (final p in cards) p.id], [_b, _a]);
    expect(store.ids, isEmpty);
    expect(adapter.requests.single.method, 'POST');

    await repo.record(_c, signedIn: true);
    expect(account, [_c, _b, _a]);
    expect(store.ids, isEmpty);
    expect([for (final p in await repo.list(signedIn: true)) p.id], [_c, _b, _a]);
    expect(adapter.requests.last.method, 'GET');

    await repo.clear(signedIn: true);
    expect(account, isEmpty);
    expect(adapter.requests.last.path, '/api/v1/store/account/recently-viewed');
  });

  test('the device list is capped', () async {
    for (var i = 0; i < recentLimit + 5; i++) {
      await repo.record('0193a3c0-0000-7000-8000-${'$i'.padLeft(12, '0')}', signedIn: false);
    }
    expect(store.ids, hasLength(recentLimit));
    expect(store.ids.first, endsWith('24'));
  });
}
