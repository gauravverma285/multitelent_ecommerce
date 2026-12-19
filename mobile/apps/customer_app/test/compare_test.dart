import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/screens/compare_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

String _id(int n) => '00000000-0000-0000-0000-00000000000$n';

const _bootstrap = StoreBootstrap(
  tenantId: 't1',
  slug: 'demo',
  name: 'Demo',
  currency: 'INR',
  locale: 'en',
  branding: StoreBranding(storeName: 'Demo', primaryColor: '#111827', secondaryColor: '#f59e0b'),
  modules: {'core', compareModule},
);

final _all = {
  _id(1): CompareProduct(
    id: _id(1),
    name: 'Stone mug',
    slug: 'stone-mug',
    availability: 'in_stock',
    priceMin: '450.00',
    priceMax: '450.00',
    rating: 4.5,
    reviewCount: 2,
    variantId: 'v1',
    values: const {'material': 'Stoneware', 'warranty': '1 year'},
  ),
  _id(2): CompareProduct(
    id: _id(2),
    name: 'Steel kettle',
    slug: 'steel-kettle',
    availability: 'in_stock',
    priceMin: '1200.00',
    priceMax: '1200.00',
    values: const {'material': 'Steel', 'warranty': '1 year', 'capacity': '1.5 l'},
  ),
};

const _attributes = [
  (code: 'material', name: 'Material'),
  (code: 'capacity', name: 'Capacity'),
  (code: 'warranty', name: 'Warranty'),
];

Future<InMemoryCompareStore> _pump(WidgetTester tester, Widget child, List<String> ids) async {
  final store = InMemoryCompareStore(ids);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        storeBootstrapProvider.overrideWith((ref) async => _bootstrap),
        compareStoreProvider.overrideWithValue(store),
        compareDataProvider.overrideWith((ref) async {
          final chosen = ref.watch(compareIdsProvider);
          return CompareData(
            products: [
              for (final id in chosen)
                if (_all[id] != null) _all[id]!,
            ],
            attributes: _attributes,
          );
        }),
      ],
      child: MaterialApp(home: child),
    ),
  );
  await tester.pumpAndSettle();
  return store;
}

Color? _rowColor(WidgetTester tester, String key) =>
    ((tester.widget<Container>(find.byKey(Key('row-$key')))).decoration as BoxDecoration?)?.color;

void main() {
  test('toggleCompare keeps at most four and parseCompareIds drops bad values', () {
    var ids = <String>[];
    for (var n = 1; n <= 4; n++) {
      final r = toggleCompare(ids, _id(n));
      expect(r.full, isFalse);
      ids = r.ids;
    }
    final fifth = toggleCompare(ids, _id(5));
    expect(fifth.full, isTrue);
    expect(fifth.ids, ids);
    expect(toggleCompare(ids, _id(2)).ids, [_id(1), _id(3), _id(4)]);
    expect(parseCompareIds('["${_id(1)}","x",7,"${_id(1)}"]'), [_id(1)]);
    expect(parseCompareIds('not json'), isEmpty);
  });

  test('compareRows marks rows whose values differ and fills gaps', () {
    final rows = compareRows(
      CompareData(products: _all.values.toList(), attributes: _attributes),
      (a) => '₹$a',
    );
    final byKey = {for (final r in rows) r.key: r};
    expect(rows.map((r) => r.key), [
      'price',
      'rating',
      'stock',
      'attr:material',
      'attr:capacity',
      'attr:warranty',
    ]);
    expect(byKey['price']!.differs, isTrue);
    expect(byKey['stock']!.differs, isFalse);
    expect(byKey['attr:warranty']!.differs, isFalse);
    expect(byKey['attr:capacity']!.cells, [emptyValue, '1.5 l']);
    expect(byKey['rating']!.cells, ['4.5 ★ (2 reviews)', 'No reviews yet']);
  });

  testWidgets('compare screen shows products side by side and highlights differences', (
    tester,
  ) async {
    final store = await _pump(tester, const CompareScreen(), [_id(1), _id(2)]);

    expect(find.text('Stone mug'), findsOneWidget);
    expect(find.text('Steel kettle'), findsOneWidget);
    expect(find.text('Add to cart'), findsOneWidget);
    expect(find.text('Choose options'), findsOneWidget);
    expect(find.text('Stoneware'), findsOneWidget);
    expect(_rowColor(tester, 'attr:material'), isNotNull);
    expect(_rowColor(tester, 'attr:warranty'), isNull);

    final scroll = tester.widget<SingleChildScrollView>(find.byKey(const Key('compare-scroll')));
    expect(scroll.scrollDirection, Axis.horizontal);

    await tester.tap(find.byKey(Key('remove-${_id(2)}')));
    await tester.pumpAndSettle();
    expect(find.text('Steel kettle'), findsNothing);
    expect(store.ids, [_id(1)]);
    expect(_rowColor(tester, 'attr:material'), isNull);
  });

  testWidgets('compare chip stops at four products', (tester) async {
    final store = await _pump(
      tester,
      Scaffold(
        body: CompareChip(productId: _id(5), name: 'Fifth'),
      ),
      [_id(1), _id(2), _id(3), _id(4)],
    );
    await tester.tap(find.byKey(Key('compare-${_id(5)}')));
    await tester.pumpAndSettle();
    expect(find.text('You can compare up to 4 products.'), findsOneWidget);
    expect(store.ids, hasLength(4));
  });
}
