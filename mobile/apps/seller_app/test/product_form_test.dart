import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:seller_app/screens/product_form.dart';
import 'package:seller_app/seller_api.dart';

const _size = CategoryAttribute(
  code: 'size',
  name: 'Size',
  type: 'dropdown',
  isVariant: true,
  isRequired: false,
  options: [(value: 's', label: 'S'), (value: 'm', label: 'M'), (value: 'l', label: 'L')],
);
const _color = CategoryAttribute(
  code: 'color',
  name: 'Color',
  type: 'dropdown',
  isVariant: true,
  isRequired: false,
  options: [(value: 'red', label: 'Red'), (value: 'blue', label: 'Blue')],
);
const _fabric = CategoryAttribute(
  code: 'fabric',
  name: 'Fabric',
  type: 'text',
  isVariant: false,
  isRequired: true,
  options: [],
);

/// Mirrors the server: one row per combination, SKU from the name and option values.
List<VariantRow> _matrix(String name, String price, Map<String, List<String>> options) {
  var combos = <Map<String, String>>[{}];
  for (final MapEntry(key: code, value: values) in options.entries) {
    combos = [
      for (final c in combos)
        for (final v in values) {...c, code: v},
    ];
  }
  return [
    for (final (i, c) in combos.indexed)
      VariantRow(
        sku: '${name.toUpperCase()}-${c.values.map((v) => v.toUpperCase()).join('-')}',
        price: price,
        options: c,
        extra: {'is_default': i == 0, 'weight_grams': null},
      ),
  ];
}

class FakeApi implements SellerApi {
  Map<String, dynamic>? saved;
  final stockChanges = <(String, int)>[];
  Object? saveError;

  @override
  Future<List<CategoryOption>> categories() async => const [
    CategoryOption(id: 'c1', name: 'Apparel', depth: 0),
    CategoryOption(id: 'c2', name: 'Polo', depth: 1),
  ];

  @override
  Future<List<CategoryAttribute>> categoryAttributes(String category) async =>
      category == 'c2' ? const [_color, _size, _fabric] : const [];

  @override
  Future<List<VariantRow>> variantMatrix({
    required String name,
    required String price,
    required String category,
    required Map<String, List<String>> options,
  }) async => _matrix(name, price, options);

  @override
  Future<SellerProduct> saveProduct({
    String? id,
    required String name,
    required String description,
    required bool active,
    required List<String> mediaIds,
    required List<VariantRow> variants,
    String? primaryCategory,
    List<String> categories = const [],
    Map<String, dynamic> attributes = const {},
    List<String> variantAttributes = const [],
  }) async {
    if (saveError != null) throw saveError!;
    saved = {
      'id': id,
      'category': primaryCategory,
      'attributes': attributes,
      'variant_attributes': variantAttributes,
      'variants': [for (final v in variants) v.toJson()],
    };
    return SellerProduct.fromJson({
      'id': id ?? 'p9',
      'name': name,
      'status': 'active',
      'approval_status': 'pending',
      'type': 'variable',
      'variants': [
        for (final (i, v) in variants.indexed) {...v.toJson(), 'id': v.id ?? 'new$i'},
      ],
      'media': [],
    });
  }

  @override
  Future<void> adjustStock(String variant, int change, String reason) async =>
      stockChanges.add((variant, change));

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

final _polo = SellerProduct.fromJson({
  'id': 'p1',
  'name': 'Polo',
  'status': 'active',
  'approval_status': 'approved',
  'type': 'variable',
  'primary_category': 'c2',
  'categories': ['c2'],
  'attributes': {'fabric': 'Pique'},
  'variant_attributes': ['size'],
  'variants': [
    {
      'id': 'v1',
      'sku': 'POLO-S',
      'price': '799.00',
      'compare_at_price': '999.00',
      'options': {'size': 's'},
      'is_active': true,
      'is_default': true,
      'weight_grams': 300,
    },
    {
      'id': 'v2',
      'sku': 'POLO-M',
      'price': '849.00',
      'options': {'size': 'm'},
      'is_active': true,
    },
  ],
  'media': [],
});

Future<void> _pump(WidgetTester tester, FakeApi api, [SellerProduct? product]) async {
  tester.view.physicalSize = const Size(1200, 6000);
  tester.view.devicePixelRatio = 1.5;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [sellerApiProvider.overrideWithValue(api)],
      child: MaterialApp(
        home: ProductFormScreen(
          product: product,
          stock: product == null
              ? const []
              : [
                  StockRow.fromJson({
                    'variant': 'v1',
                    'product': 'Polo',
                    'sku': 'POLO-S',
                    'on_hand': 4,
                    'reserved': 0,
                  }),
                ],
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _choose(WidgetTester tester, Key dropdown, String item) async {
  await tester.tap(find.byKey(dropdown));
  await tester.pumpAndSettle();
  await tester.tap(find.text(item).last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('adding an option generates one row per value; rows are editable', (tester) async {
    final api = FakeApi();
    await _pump(tester, api);
    // Without a category there are no options to choose.
    expect(
      tester.widget<SwitchListTile>(find.byKey(const Key('product-has-variants'))).onChanged,
      isNull,
    );

    await tester.enterText(find.byKey(const Key('product-name')), 'Polo');
    await _choose(tester, const Key('product-category'), '  Polo');
    expect(find.text('For example Color, Size.'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('attr-fabric')), 'Pique');

    await tester.tap(find.byKey(const Key('product-has-variants')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('product-sku')), findsNothing);
    await _choose(tester, const Key('option-0'), 'Size');
    await tester.tap(find.byKey(const Key('value-size-s')));
    await tester.tap(find.byKey(const Key('value-size-m')));
    await tester.enterText(find.byKey(const Key('variants-price')), '799');
    await tester.tap(find.byKey(const Key('generate-variants')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('variant-0')), findsOneWidget);
    expect(find.byKey(const Key('variant-1')), findsOneWidget);
    expect(find.text('S'), findsWidgets);
    expect(
      tester.widget<TextFormField>(find.byKey(const Key('variant-sku-1'))).controller!.text,
      'POLO-M',
    );

    // Edit a row: price, compare-at price, opening stock, and switch one off.
    await tester.enterText(find.byKey(const Key('variant-price-1')), '849');
    await tester.enterText(find.byKey(const Key('variant-compare-1')), '999');
    await tester.enterText(find.byKey(const Key('variant-stock-0')), '5');
    await tester.tap(find.byKey(const Key('variant-active-1')));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('product-save')));
    await tester.pumpAndSettle();
    final saved = api.saved!;
    expect(saved['category'], 'c2');
    expect(saved['attributes'], {'fabric': 'Pique'});
    expect(saved['variant_attributes'], ['size']);
    final rows = saved['variants'] as List;
    expect(
      [for (final r in rows) (r['sku'], r['price'], r['is_active'])],
      [('POLO-S', '799', true), ('POLO-M', '849', false)],
    );
    expect(rows[1]['compare_at_price'], '999');
    expect(rows[0]['options'], {'size': 's'});
    expect(api.stockChanges, [('new0', 5)]);
  });

  testWidgets('a second option multiplies the rows and invalid rows block saving', (tester) async {
    final api = FakeApi();
    await _pump(tester, api);
    await tester.enterText(find.byKey(const Key('product-name')), 'Tee');
    await _choose(tester, const Key('product-category'), '  Polo');
    await tester.enterText(find.byKey(const Key('attr-fabric')), 'Cotton');
    await tester.tap(find.byKey(const Key('product-has-variants')));
    await tester.pumpAndSettle();
    await _choose(tester, const Key('option-0'), 'Size');
    await tester.tap(find.byKey(const Key('value-size-s')));
    await tester.tap(find.byKey(const Key('value-size-l')));
    await tester.tap(find.byKey(const Key('add-option')));
    await tester.pumpAndSettle();
    await _choose(tester, const Key('option-1'), 'Color');
    await tester.tap(find.byKey(const Key('value-color-red')));
    await tester.tap(find.byKey(const Key('value-color-blue')));
    await tester.tap(find.byKey(const Key('generate-variants')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('variant-3')), findsOneWidget);
    expect(find.byKey(const Key('add-option')), findsNothing); // both options are in use

    // No price yet: each row says so and nothing is sent.
    await tester.tap(find.byKey(const Key('product-save')));
    await tester.pumpAndSettle();
    expect(find.text('Enter a price like 499 or 499.50.'), findsNWidgets(4));
    expect(api.saved, isNull);

    // Server-side errors show on the row they belong to.
    for (var i = 0; i < 4; i++) {
      await tester.enterText(find.byKey(Key('variant-price-$i')), '500');
    }
    api.saveError = ApiException(
      status: 409,
      code: 'invalid',
      message: 'Please fix the highlighted fields.',
      fields: {
        'variants[2].sku': ['This SKU is already used.'],
      },
    );
    await tester.tap(find.byKey(const Key('product-save')));
    await tester.pumpAndSettle();
    final sku2 = find.descendant(
      of: find.byKey(const Key('variant-2')),
      matching: find.text('This SKU is already used.'),
    );
    expect(sku2, findsOneWidget);
  });

  testWidgets('editing keeps existing rows and their ids when adding a value', (tester) async {
    final api = FakeApi();
    await _pump(tester, api, _polo);
    expect(find.byKey(const Key('variant-1')), findsOneWidget);
    expect(find.text('On sale · 4 in stock'), findsOneWidget);
    // A product saved with variants keeps them.
    expect(
      tester.widget<SwitchListTile>(find.byKey(const Key('product-has-variants'))).onChanged,
      isNull,
    );
    expect(find.byKey(const Key('value-size-m')), findsOneWidget);
    expect(tester.widget<FilterChip>(find.byKey(const Key('value-size-m'))).selected, isTrue);

    await tester.enterText(find.byKey(const Key('variant-price-0')), '749');
    await tester.tap(find.byKey(const Key('value-size-l')));
    await tester.enterText(find.byKey(const Key('variants-price')), '899');
    await tester.tap(find.byKey(const Key('generate-variants')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('variant-2')), findsOneWidget);
    // The edited row survived regeneration.
    expect(
      tester.widget<TextFormField>(find.byKey(const Key('variant-price-0'))).controller!.text,
      '749',
    );
    await tester.enterText(find.byKey(const Key('variant-stock-2')), '3');
    await tester.tap(find.byKey(const Key('product-save')));
    await tester.pumpAndSettle();

    final rows = api.saved!['variants'] as List;
    expect([for (final r in rows) r['id']], ['v1', 'v2', null]);
    expect([for (final r in rows) r['price']], ['749', '849', '899']);
    // Fields the app does not edit go back unchanged.
    expect(rows[0]['weight_grams'], 300);
    expect(api.saved!['attributes'], {'fabric': 'Pique'});
    expect(api.stockChanges, [('new2', 3)]);
  });
}
