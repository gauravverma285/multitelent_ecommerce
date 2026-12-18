import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:seller_app/screens/payout_details_screen.dart';
import 'package:seller_app/seller_api.dart';

/// Phase 13 step 9: payout details (bank account or UPI id) in the seller app, against a fake
/// API.

Map<String, dynamic> _details({String method = 'bank', bool locked = false}) => {
  'method': method,
  'bank_account_name': 'Craft House',
  'bank_ifsc': 'HDFC0001234',
  'bank_account': '•••• 9012',
  'upi_id': method == 'upi' ? 'cr•••@okhdfc' : '',
  'destination': method == 'upi' ? 'UPI cr•••@okhdfc' : 'Bank •••• 9012 (HDFC0001234)',
  'changed_at': null,
  'locked': locked,
};

class FakeApi implements SellerApi {
  final saved = <Map<String, dynamic>>[];
  Object? failWith;

  @override
  Future<PayoutDetails> savePayoutDetails(Map<String, dynamic> body) async {
    saved.add(body);
    if (failWith != null) throw failWith!;
    return PayoutDetails.fromJson(_details(method: body['method'] as String));
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _wrap(Widget child, FakeApi api) => ProviderScope(
  overrides: [sellerApiProvider.overrideWithValue(api)],
  child: MaterialApp(home: Scaffold(body: child)),
);

void main() {
  test('the body sends the account number only when typed', () {
    expect(payoutDetailsBody(method: 'bank', name: ' Craft House ', ifsc: 'hdfc0001234'), {
      'method': 'bank',
      'bank_account_name': 'Craft House',
      'bank_ifsc': 'HDFC0001234',
    });
    expect(
      payoutDetailsBody(
        method: 'bank',
        name: 'A B C',
        ifsc: 'ICIC0000001',
        accountNumber: '9988 7766 5544',
      ),
      {
        'method': 'bank',
        'bank_account_name': 'A B C',
        'bank_ifsc': 'ICIC0000001',
        'bank_account_number': '998877665544',
      },
    );
    expect(payoutDetailsBody(method: 'upi', upiId: ' craft@okhdfc '), {
      'method': 'upi',
      'upi_id': 'craft@okhdfc',
    });
  });

  test('balance reads the amount being paid out', () {
    final b = Balance.fromJson({
      'available': '0.00',
      'held': '10.00',
      'in_payout': '1800.00',
      'paid_out': '0.00',
      'lifetime_earnings': '1810.00',
    });
    expect(b.inPayout, '1800.00');
  });

  testWidgets('seller switches payouts to a UPI id', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(
      _wrap(PayoutDetailsForm(details: PayoutDetails.fromJson(_details())), api),
    );
    expect(find.text('Bank •••• 9012 (HDFC0001234)'), findsOneWidget);
    await tester.tap(find.text('UPI id'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('payout-upi')), 'craft.house@okhdfc');
    await tester.tap(find.byKey(const Key('payout-save')));
    await tester.pumpAndSettle();
    expect(api.saved.single, {'method': 'upi', 'upi_id': 'craft.house@okhdfc'});
    expect(find.text('UPI cr•••@okhdfc'), findsOneWidget);
    expect(find.textContaining('Payout details saved'), findsOneWidget);
  });

  testWidgets('server field errors show under the field', (tester) async {
    final api = FakeApi()
      ..failWith = ApiException(
        status: 400,
        code: 'invalid',
        message: 'Please fix the highlighted fields.',
        fields: {
          'bank_account_number': ['Enter the account number again to change the bank.'],
        },
      );
    await tester.pumpWidget(
      _wrap(PayoutDetailsForm(details: PayoutDetails.fromJson(_details())), api),
    );
    await tester.enterText(find.byKey(const Key('payout-bank-ifsc')), 'ICIC0000001');
    await tester.tap(find.byKey(const Key('payout-save')));
    await tester.pumpAndSettle();
    expect(find.text('Enter the account number again to change the bank.'), findsOneWidget);
  });

  testWidgets('details are locked while a payout is being paid', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(
      _wrap(PayoutDetailsForm(details: PayoutDetails.fromJson(_details(locked: true))), api),
    );
    expect(find.textContaining('being paid'), findsOneWidget);
    final save = tester.widget<FilledButton>(find.byKey(const Key('payout-save')));
    expect(save.onPressed, isNull);
  });
}
