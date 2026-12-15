/// In-app online payment (Phase 11).
///
/// The server creates the Razorpay order (`checkout` / `pay`), the native sheet collects the
/// payment, and the result goes back to `verify-payment`, where the signature is checked. The app
/// never decides that an order is paid. In development the backend simulator stands in for
/// Razorpay, so no keys or real money are involved.
library;

import 'dart:async';

import 'package:commerce_core/commerce_core.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:razorpay_flutter/razorpay_flutter.dart';

sealed class PaymentOutcome {
  const PaymentOutcome();
}

class PaymentSucceeded extends PaymentOutcome {
  const PaymentSucceeded(this.proof);

  final PaymentProof proof;
}

class PaymentCancelled extends PaymentOutcome {
  const PaymentCancelled();
}

class PaymentFailed extends PaymentOutcome {
  const PaymentFailed(this.message);

  final String message;
}

/// Opens the payment UI. Replaced by a fake in tests.
abstract class PaymentSheet {
  Future<PaymentOutcome> open(
    PaymentParams params, {
    required String storeName,
    required String description,
    String email = '',
  });
}

class RazorpaySheet implements PaymentSheet {
  @override
  Future<PaymentOutcome> open(
    PaymentParams params, {
    required String storeName,
    required String description,
    String email = '',
  }) {
    final done = Completer<PaymentOutcome>();
    final razorpay = Razorpay();
    void finish(PaymentOutcome o) {
      if (!done.isCompleted) done.complete(o);
      razorpay.clear();
    }

    razorpay
      ..on(Razorpay.EVENT_PAYMENT_SUCCESS, (PaymentSuccessResponse r) {
        if (r.paymentId == null || r.signature == null) {
          finish(const PaymentFailed('The payment could not be confirmed.'));
          return;
        }
        finish(
          PaymentSucceeded(
            PaymentProof(
              orderId: r.orderId ?? params.orderId,
              paymentId: r.paymentId!,
              signature: r.signature!,
            ),
          ),
        );
      })
      ..on(Razorpay.EVENT_PAYMENT_ERROR, (PaymentFailureResponse r) {
        finish(
          r.code == Razorpay.PAYMENT_CANCELLED
              ? const PaymentCancelled()
              : PaymentFailed(r.message?.isNotEmpty == true ? r.message! : 'Payment failed.'),
        );
      })
      ..on(Razorpay.EVENT_EXTERNAL_WALLET, (ExternalWalletResponse _) {
        // The wallet app finishes the payment; the webhook confirms it on the server.
        finish(const PaymentCancelled());
      });
    razorpay.open({
      'key': params.keyId,
      'order_id': params.orderId,
      'amount': params.amount,
      'currency': params.currency,
      'name': storeName,
      'description': description,
      'prefill': {if (email.isNotEmpty) 'email': email},
    });
    return done.future;
  }
}

final paymentSheetProvider = Provider<PaymentSheet>((ref) => RazorpaySheet());

/// Pays for [number] with [params] and returns the order as the server sees it afterwards.
/// Returns null when the shopper cancelled; throws [ApiException] or [PaymentFailed].
Future<OrderDetail?> payOrder(WidgetRef ref, String number, PaymentParams params) async {
  final repo = ref.read(orderRepositoryProvider);
  final PaymentProof proof;
  if (params.simulated) {
    proof = await repo.simulatePayment(number);
  } else {
    final store = ref.read(storeBootstrapProvider).value;
    final outcome = await ref
        .read(paymentSheetProvider)
        .open(
          params,
          storeName: store?.name ?? '',
          description: 'Order $number',
          email: ref.read(sessionProvider).value?.email ?? '',
        );
    switch (outcome) {
      case PaymentCancelled():
        return null;
      case PaymentFailed():
        throw outcome;
      case PaymentSucceeded(:final proof):
        return _verify(ref, number, proof);
    }
  }
  return _verify(ref, number, proof);
}

Future<OrderDetail> _verify(WidgetRef ref, String number, PaymentProof proof) async {
  final order = await ref.read(orderRepositoryProvider).verifyPayment(number, proof);
  ref
    ..invalidate(orderProvider(number))
    ..invalidate(ordersProvider);
  return order;
}
