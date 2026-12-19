/// Cart, checkout and orders for signed-in customers (Phase 8; online payment Phase 11).
library;

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_exception.dart';
import 'providers.dart';

Future<T> _guard<T>(Future<T> Function() call) async {
  try {
    return await call();
  } on DioException catch (e) {
    throw ApiException.fromDio(e);
  }
}

String _s(Object? v) => v is String ? v : (v?.toString() ?? '');

List<(String, String)> _custom(Object? v) => [
  for (final c in v as List? ?? []) ((c as Map)['label'] as String, _s(c['value'])),
];

class CartLine {
  const CartLine({
    required this.id,
    required this.productName,
    required this.variantLabel,
    required this.quantity,
    required this.lineTotal,
    required this.status,
    this.customization = const [],
  });

  factory CartLine.fromJson(Map<String, dynamic> j) => CartLine(
    id: j['id'] as String,
    productName: j['product_name'] as String,
    variantLabel: _s(j['variant_label']),
    quantity: j['quantity'] as int,
    lineTotal: _s(j['line_total']),
    status: _s(j['status']),
    customization: _custom(j['customization']),
  );

  /// Personalisation entered by the shopper: (label, value).
  final List<(String, String)> customization;
  final String id;
  final String productName;
  final String variantLabel;
  final int quantity;
  final String lineTotal;
  final String status;
}

/// Loyalty points on the cart (signed-in customers of stores with the Loyalty module).
class CartPoints {
  const CartPoints({
    required this.available,
    required this.usable,
    required this.value,
    required this.minPoints,
    required this.problem,
    required this.using,
  });

  factory CartPoints.fromJson(Map<String, dynamic> j) => CartPoints(
    available: j['available'] as int? ?? 0,
    usable: j['usable'] as int? ?? 0,
    value: _s(j['value'] ?? '0.00'),
    minPoints: j['min_points'] as int? ?? 0,
    problem: _s(j['problem']),
    using: j['using'] == true,
  );

  /// The customer's balance.
  final int available;

  /// Points this cart can use now (0 if none) and what they take off.
  final int usable;
  final String value;
  final int minPoints;

  /// Why points cannot be used, if they cannot.
  final String problem;
  final bool using;
}

/// A gift card entered at checkout; the server decides what it pays.
class CartGiftCard {
  const CartGiftCard({
    required this.id,
    required this.last4,
    required this.balance,
    required this.applied,
    required this.problem,
  });

  factory CartGiftCard.fromJson(Map<String, dynamic> j) => CartGiftCard(
    id: j['id'] as String,
    last4: _s(j['last4']),
    balance: _s(j['balance']),
    applied: _s(j['applied']),
    problem: _s(j['problem']),
  );

  final String id;
  final String last4;
  final String balance;
  final String applied;
  final String problem;
}

class Cart {
  const Cart({
    required this.lines,
    required this.subtotal,
    required this.shipping,
    required this.total,
    required this.itemCount,
    required this.hasProblems,
    this.discount = '0.00',
    this.shippingDiscount = '0.00',
    this.couponCode = '',
    this.couponName = '',
    this.couponAutomatic = false,
    this.couponProblem = '',
    this.points,
    this.pointsDiscount = '0.00',
    this.giftCards = const [],
    this.giftCardTotal = '0.00',
    String? amountDue,
  }) : amountDue = amountDue ?? total;

  factory Cart.fromJson(Map<String, dynamic> j) => Cart(
    lines: [for (final l in j['lines'] as List) CartLine.fromJson(l as Map<String, dynamic>)],
    subtotal: _s(j['subtotal']),
    shipping: _s(j['shipping_total']),
    total: _s(j['total']),
    itemCount: j['item_count'] as int? ?? 0,
    hasProblems: (j['problems'] as List? ?? []).isNotEmpty,
    discount: _s(j['discount_total'] ?? '0.00'),
    shippingDiscount: _s(j['shipping_discount'] ?? '0.00'),
    couponCode: j['coupon_code'] as String? ?? '',
    couponName: (j['coupon'] as Map?)?['name'] as String? ?? '',
    couponAutomatic: (j['coupon'] as Map?)?['automatic'] == true,
    couponProblem: j['coupon_problem'] as String? ?? '',
    points: j['points'] is Map ? CartPoints.fromJson((j['points'] as Map).cast()) : null,
    pointsDiscount: _s(j['points_discount'] ?? '0.00'),
    giftCards: [
      for (final g in (j['gift_cards'] as List?) ?? const [])
        CartGiftCard.fromJson((g as Map).cast<String, dynamic>()),
    ],
    giftCardTotal: _s(j['gift_card_total'] ?? '0.00'),
    amountDue: j['amount_due'] == null ? null : _s(j['amount_due']),
  );

  final List<CartLine> lines;
  final String subtotal;
  final String shipping;
  final String total;
  final int itemCount;
  final bool hasProblems;

  /// Phase 10 promotions: amounts computed by the server.
  final String discount;
  final String shippingDiscount;
  final String couponCode; // the code the shopper entered ('' if none)
  final String couponName; // the applied offer (code or automatic promotion)
  final bool couponAutomatic;
  final String couponProblem;

  /// Phase 14: points (part of [discount]) and gift cards, all decided by the server.
  final CartPoints? points;
  final String pointsDiscount;
  final List<CartGiftCard> giftCards;
  final String giftCardTotal;

  /// What is left to pay after gift cards (online or cash on delivery).
  final String amountDue;

  /// The coupon or offer part of [discount] (without points).
  String get couponDiscount {
    final total = double.tryParse(discount) ?? 0;
    final points = (double.tryParse(pointsDiscount) ?? 0).clamp(0, total);
    return (total - points).toStringAsFixed(2);
  }

  /// Gift cards pay for everything: there is no payment method to choose.
  bool get paidByGiftCards =>
      (double.tryParse(giftCardTotal) ?? 0) > 0 && (double.tryParse(amountDue) ?? 0) <= 0;
}

class OrderSummary {
  const OrderSummary({
    required this.number,
    required this.status,
    required this.statusLabel,
    required this.total,
    required this.createdAt,
  });

  factory OrderSummary.fromJson(Map<String, dynamic> j) => OrderSummary(
    number: j['number'] as String,
    status: j['status'] as String,
    statusLabel: _s(j['status_label']),
    total: _s(j['total']),
    createdAt: DateTime.parse(j['created_at'] as String),
  );

  final String number;
  final String status;
  final String statusLabel;
  final String total;
  final DateTime createdAt;
}

class OrderDetail extends OrderSummary {
  const OrderDetail({
    required super.number,
    required super.status,
    required super.statusLabel,
    required super.total,
    required super.createdAt,
    required this.paymentStatusLabel,
    required this.lines,
    required this.events,
    required this.canCancel,
    this.paymentMethod = '',
    this.paymentStatus = '',
    this.lineCustomization = const [],
    this.amountToPay,
  });

  factory OrderDetail.fromJson(Map<String, dynamic> j) {
    final s = OrderSummary.fromJson(j);
    return OrderDetail(
      number: s.number,
      status: s.status,
      statusLabel: s.statusLabel,
      total: s.total,
      createdAt: s.createdAt,
      paymentStatusLabel: _s(j['payment_status_label']),
      lines: [
        for (final l in j['lines'] as List)
          ('${(l as Map)['quantity']} × ${l['product_name']}', _s(l['line_total'])),
      ],
      events: [
        for (final e in j['events'] as List)
          (DateTime.parse((e as Map)['created_at'] as String), e['message'] as String),
      ],
      canCancel: j['can_cancel'] as bool? ?? false,
      paymentMethod: _s(j['payment_method']),
      paymentStatus: _s(j['payment_status']),
      lineCustomization: [for (final l in j['lines'] as List) _custom((l as Map)['customization'])],
      amountToPay: j['amount_to_pay'] as String?,
    );
  }

  final String paymentMethod;
  final String paymentStatus;

  /// Personalisation per line, in the same order as [lines].
  final List<List<(String, String)>> lineCustomization;

  /// What can be paid online now: the order awaiting payment, or the balance of a deposit order
  /// (Phase 12). Null when nothing is due, or from an older server.
  final String? amountToPay;

  /// Online order still waiting for payment, or a deposit order with its balance due.
  bool get awaitingPayment =>
      paymentMethod == 'razorpay' && (amountToPay != null || status == 'pending_payment');

  final String paymentStatusLabel;
  final List<(String, String)> lines;
  final List<(DateTime, String)> events;
  final bool canCancel;
}

/// What the store accepts at checkout.
class CheckoutOptions {
  const CheckoutOptions({
    required this.codAvailable,
    required this.onlineAvailable,
    required this.simulator,
    this.codMaxAmount,
    this.giftCards = false,
  });

  factory CheckoutOptions.fromJson(Map<String, dynamic> j) => CheckoutOptions(
    giftCards: j['gift_cards'] as bool? ?? false,
    codAvailable: j['cod_available'] as bool? ?? false,
    onlineAvailable: j['online_available'] as bool? ?? false,
    simulator: j['simulator'] as bool? ?? false,
    codMaxAmount: j['cod_max_amount'] as String?,
  );

  final bool codAvailable;
  final bool onlineAvailable;

  /// Development only: payments go through the backend simulator, not Razorpay.
  final bool simulator;
  final String? codMaxAmount;

  /// Gift cards can pay for orders (Phase 14).
  final bool giftCards;
}

/// Parameters to open the Razorpay checkout for an order.
class PaymentParams {
  const PaymentParams({
    required this.keyId,
    required this.orderId,
    required this.amount,
    required this.currency,
    required this.simulated,
  });

  factory PaymentParams.fromJson(Map<String, dynamic> j) => PaymentParams(
    keyId: j['key_id'] as String,
    orderId: j['order_id'] as String,
    amount: j['amount'] as int,
    currency: j['currency'] as String,
    simulated: j['simulated'] as bool? ?? false,
  );

  final String keyId;
  final String orderId;
  final int amount; // minor units (paise)
  final String currency;
  final bool simulated;
}

/// The three values Razorpay returns on success; the server checks the signature.
class PaymentProof {
  const PaymentProof({required this.orderId, required this.paymentId, required this.signature});

  factory PaymentProof.fromJson(Map<String, dynamic> j) => PaymentProof(
    orderId: j['razorpay_order_id'] as String,
    paymentId: j['razorpay_payment_id'] as String,
    signature: j['razorpay_signature'] as String,
  );

  final String orderId;
  final String paymentId;
  final String signature;

  Map<String, String> toJson() => {
    'razorpay_order_id': orderId,
    'razorpay_payment_id': paymentId,
    'razorpay_signature': signature,
  };
}

class CheckoutResult {
  const CheckoutResult({required this.number, this.payment});

  final String number;

  /// Set for online payment: open the payment sheet with it.
  final PaymentParams? payment;
}

class OrderRepository {
  OrderRepository(this._ref);

  final Ref _ref;
  Dio get _dio => _ref.read(apiClientProvider).dio;
  static const _p = '/api/v1/store';

  Future<Cart> cart() => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>('$_p/cart');
    return Cart.fromJson(res.data!);
  });

  Future<Cart> add(
    String variantId, {
    int quantity = 1,
    Map<String, String> customization = const {},
  }) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/cart/lines',
      data: {
        'variant': variantId,
        'quantity': quantity,
        if (customization.isNotEmpty) 'customization': customization,
      },
    );
    return Cart.fromJson(res.data!);
  });

  Future<Cart> setQuantity(String lineId, int quantity) => _guard(() async {
    final res = await _dio.patch<Map<String, dynamic>>(
      '$_p/cart/lines/$lineId',
      data: {'quantity': quantity},
    );
    return Cart.fromJson(res.data!);
  });

  /// Apply a discount code (throws [ApiException] with a `code` field error when it does not apply).
  Future<Cart> applyCoupon(String code) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>('$_p/cart/coupon', data: {'code': code});
    return Cart.fromJson(res.data!);
  });

  Future<Cart> removeCoupon() => _guard(() async {
    final res = await _dio.delete<Map<String, dynamic>>('$_p/cart/coupon');
    return Cart.fromJson(res.data!);
  });

  /// Spend (or stop spending) points; the server decides how many.
  Future<Cart> usePoints(bool use) => _guard(() async {
    final res = await _dio.put<Map<String, dynamic>>('$_p/cart/points', data: {'use': use});
    return Cart.fromJson(res.data!);
  });

  /// Pay with a gift card (throws [ApiException] when the code is wrong or the card cannot pay).
  Future<Cart> addGiftCard(String code) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>('$_p/cart/gift-cards', data: {'code': code});
    return Cart.fromJson(res.data!);
  });

  Future<Cart> removeGiftCard(String cardId) => _guard(() async {
    final res = await _dio.delete<Map<String, dynamic>>('$_p/cart/gift-cards/$cardId');
    return Cart.fromJson(res.data!);
  });

  /// Cash on delivery to a saved address (or a new one). Returns the order number.
  Future<String> checkoutCod({String? addressId, Map<String, String>? address}) async =>
      (await checkout(method: 'cod', addressId: addressId, address: address)).number;

  /// Place the order. For `razorpay` the result carries the payment parameters.
  Future<CheckoutResult> checkout({
    required String method,
    String? addressId,
    Map<String, String>? address,
  }) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/checkout',
      data: {
        'payment_method': method,
        'address_id': ?addressId,
        'address': ?address,
        if (address != null) 'save_address': true,
      },
    );
    final payment = res.data!['payment'];
    return CheckoutResult(
      number: (res.data!['order'] as Map)['number'] as String,
      payment: payment is Map<String, dynamic> ? PaymentParams.fromJson(payment) : null,
    );
  });

  Future<CheckoutOptions> checkoutOptions() => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>('$_p/checkout/options');
    return CheckoutOptions.fromJson(res.data!);
  });

  /// Start (or restart) online payment for a pending order.
  Future<PaymentParams> pay(String number) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>('$_p/account/orders/$number/pay');
    return PaymentParams.fromJson(res.data!);
  });

  /// Send the payment result to the server, which checks the signature.
  Future<OrderDetail> verifyPayment(String number, PaymentProof proof) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/account/orders/$number/verify-payment',
      data: proof.toJson(),
    );
    return OrderDetail.fromJson(res.data!);
  });

  /// Development only: a signed result from the backend's payment simulator.
  Future<PaymentProof> simulatePayment(String number) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/account/orders/$number/simulate-payment',
    );
    return PaymentProof.fromJson(res.data!);
  });

  Future<List<OrderSummary>> orders() => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>('$_p/account/orders');
    return [
      for (final o in res.data!['results'] as List)
        OrderSummary.fromJson(o as Map<String, dynamic>),
    ];
  });

  Future<OrderDetail> order(String number) => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>('$_p/account/orders/$number');
    return OrderDetail.fromJson(res.data!);
  });

  Future<OrderDetail> cancel(String number) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/account/orders/$number/cancel',
      data: {'reason': 'Cancelled in the app'},
    );
    return OrderDetail.fromJson(res.data!);
  });
}

final orderRepositoryProvider = Provider<OrderRepository>(OrderRepository.new);
final checkoutOptionsProvider = FutureProvider<CheckoutOptions>(
  (ref) => ref.watch(orderRepositoryProvider).checkoutOptions(),
);
final cartProvider = FutureProvider<Cart>((ref) => ref.watch(orderRepositoryProvider).cart());
final ordersProvider = FutureProvider<List<OrderSummary>>(
  (ref) => ref.watch(orderRepositoryProvider).orders(),
);
final orderProvider = FutureProvider.family<OrderDetail, String>(
  (ref, number) => ref.watch(orderRepositoryProvider).order(number),
);
