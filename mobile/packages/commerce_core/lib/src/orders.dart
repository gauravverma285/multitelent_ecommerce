/// Cart, checkout (cash on delivery) and orders for signed-in customers (Phase 8).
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

class CartLine {
  const CartLine({
    required this.id,
    required this.productName,
    required this.variantLabel,
    required this.quantity,
    required this.lineTotal,
    required this.status,
  });

  factory CartLine.fromJson(Map<String, dynamic> j) => CartLine(
    id: j['id'] as String,
    productName: j['product_name'] as String,
    variantLabel: _s(j['variant_label']),
    quantity: j['quantity'] as int,
    lineTotal: _s(j['line_total']),
    status: _s(j['status']),
  );

  final String id;
  final String productName;
  final String variantLabel;
  final int quantity;
  final String lineTotal;
  final String status;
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
  });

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
    );
  }

  final String paymentStatusLabel;
  final List<(String, String)> lines;
  final List<(DateTime, String)> events;
  final bool canCancel;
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

  Future<Cart> add(String variantId, {int quantity = 1}) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/cart/lines',
      data: {'variant': variantId, 'quantity': quantity},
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

  /// Cash on delivery to a saved address (or a new one). Returns the order number.
  Future<String> checkoutCod({String? addressId, Map<String, String>? address}) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/checkout',
      data: {
        'payment_method': 'cod',
        'address_id': ?addressId,
        'address': ?address,
        if (address != null) 'save_address': true,
      },
    );
    return (res.data!['order'] as Map)['number'] as String;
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
final cartProvider = FutureProvider<Cart>((ref) => ref.watch(orderRepositoryProvider).cart());
final ordersProvider = FutureProvider<List<OrderSummary>>(
  (ref) => ref.watch(orderRepositoryProvider).orders(),
);
final orderProvider = FutureProvider.family<OrderDetail, String>(
  (ref, number) => ref.watch(orderRepositoryProvider).order(number),
);
