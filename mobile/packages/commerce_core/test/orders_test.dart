import 'package:commerce_core/commerce_core.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _order({String status = 'confirmed', String? amountToPay}) => {
  'number': 'ORD-0001',
  'status': status,
  'status_label': status,
  'total': '950.00',
  'created_at': '2026-12-16T10:00:00Z',
  'payment_status_label': 'Deposit paid, balance due',
  'payment_method': 'razorpay',
  'payment_status': 'partially_paid',
  'lines': <dynamic>[],
  'events': <dynamic>[],
  'can_cancel': false,
  'amount_to_pay': amountToPay,
};

void main() {
  test('a deposit order with its balance due can be paid in the app', () {
    final o = OrderDetail.fromJson(_order(amountToPay: '540.00'));
    expect(o.amountToPay, '540.00');
    expect(o.awaitingPayment, isTrue);
  });

  test('nothing to pay once paid; older servers still work by status', () {
    expect(OrderDetail.fromJson(_order()).awaitingPayment, isFalse);
    final old = _order(status: 'pending_payment')..remove('amount_to_pay');
    expect(OrderDetail.fromJson(old).awaitingPayment, isTrue);
  });
}
