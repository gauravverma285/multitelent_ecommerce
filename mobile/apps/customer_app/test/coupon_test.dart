import 'package:commerce_core/commerce_core.dart';
import 'package:customer_app/screens/order_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

Cart _cart({String code = '', String discount = '0.00'}) => Cart.fromJson({
  'lines': [],
  'subtotal': '1000.00',
  'shipping_total': '0.00',
  'total': '1000.00',
  'problems': [],
  'item_count': 1,
  'discount_total': discount,
  'shipping_discount': '0.00',
  'coupon_code': code,
  'coupon': code.isEmpty ? null : {'code': code, 'name': 'Ten off', 'automatic': false},
  'coupon_problem': '',
});

class _FakeRepo implements OrderRepository {
  final applied = <String>[];
  bool removed = false;

  @override
  Future<Cart> applyCoupon(String code) async {
    applied.add(code);
    if (code == 'NOPE') {
      throw ApiException(
        status: 400,
        code: 'coupon_invalid',
        message: 'Please fix the highlighted fields.',
        fields: {
          'code': ['This code is not valid.'],
        },
      );
    }
    return _cart(code: code, discount: '100.00');
  }

  @override
  Future<Cart> removeCoupon() async {
    removed = true;
    return _cart();
  }

  @override
  Future<Cart> cart() async => _cart();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _wrap(Widget child, _FakeRepo repo) => ProviderScope(
  overrides: [orderRepositoryProvider.overrideWithValue(repo)],
  child: MaterialApp(home: Scaffold(body: child)),
);

void main() {
  testWidgets('shows the server error when a code does not apply', (tester) async {
    final repo = _FakeRepo();
    await tester.pumpWidget(_wrap(CouponField(cart: _cart()), repo));
    await tester.enterText(find.byKey(const Key('coupon-code')), 'NOPE');
    await tester.tap(find.byKey(const Key('coupon-apply')));
    await tester.pumpAndSettle();
    expect(repo.applied, ['NOPE']);
    expect(find.text('This code is not valid.'), findsOneWidget);
  });

  testWidgets('applies a code and clears the field', (tester) async {
    final repo = _FakeRepo();
    await tester.pumpWidget(_wrap(CouponField(cart: _cart()), repo));
    await tester.enterText(find.byKey(const Key('coupon-code')), ' TEN ');
    await tester.tap(find.byKey(const Key('coupon-apply')));
    await tester.pumpAndSettle();
    expect(repo.applied, ['TEN']);
    expect(find.text('This code is not valid.'), findsNothing);
  });

  testWidgets('an applied code can be removed', (tester) async {
    final repo = _FakeRepo();
    await tester.pumpWidget(
      _wrap(
        CouponField(
          cart: _cart(code: 'TEN', discount: '100.00'),
        ),
        repo,
      ),
    );
    expect(find.text('Code TEN applied'), findsOneWidget);
    await tester.tap(find.byKey(const Key('coupon-remove')));
    await tester.pumpAndSettle();
    expect(repo.removed, isTrue);
  });

  test('parses discount fields from the cart', () {
    final c = _cart(code: 'TEN', discount: '100.00');
    expect(
      (c.discount, c.couponCode, c.couponName, c.couponAutomatic),
      ('100.00', 'TEN', 'Ten off', false),
    );
  });
}
