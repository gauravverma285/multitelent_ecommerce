import 'package:commerce_core/commerce_core.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// Seller API (`/api/v1/seller`). Every call is scoped server-side to the signed-in seller.
Future<T> _guard<T>(Future<T> Function() call) async {
  try {
    return await call();
  } on DioException catch (e) {
    throw ApiException.fromDio(e);
  }
}

Map<String, dynamic> _map(Object? v) => (v as Map).cast<String, dynamic>();
List<Map<String, dynamic>> _list(Object? v) =>
    ((v as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();

class Balance {
  const Balance({
    required this.available,
    required this.held,
    required this.paidOut,
    required this.lifetime,
  });

  factory Balance.fromJson(Map<String, dynamic> j) => Balance(
    available: j['available'] as String,
    held: j['held'] as String,
    paidOut: j['paid_out'] as String,
    lifetime: j['lifetime_earnings'] as String,
  );

  final String available;
  final String held;
  final String paidOut;
  final String lifetime;
}

class Dashboard {
  const Dashboard({
    required this.orders,
    required this.sales,
    required this.earnings,
    required this.pending,
    required this.balance,
    required this.topProducts,
  });

  factory Dashboard.fromJson(Map<String, dynamic> j) => Dashboard(
    orders: j['orders'] as int,
    sales: j['sales'] as String,
    earnings: j['earnings'] as String,
    pending: j['pending'] as int,
    balance: Balance.fromJson(_map(j['balance'])),
    topProducts: _list(j['top_products']),
  );

  final int orders;
  final String sales;
  final String earnings;
  final int pending;
  final Balance balance;
  final List<Map<String, dynamic>> topProducts;
}

class SellerProduct {
  const SellerProduct({
    required this.id,
    required this.name,
    required this.status,
    required this.approvalStatus,
    required this.rejectionReason,
    required this.description,
    required this.variantId,
    required this.sku,
    required this.price,
    required this.media,
  });

  factory SellerProduct.fromJson(Map<String, dynamic> j) {
    final variants = _list(j['variants']);
    final v = variants.isEmpty ? const <String, dynamic>{} : variants.first;
    return SellerProduct(
      id: j['id'] as String,
      name: j['name'] as String,
      status: j['status'] as String,
      approvalStatus: j['approval_status'] as String,
      rejectionReason: j['rejection_reason'] as String? ?? '',
      description: j['description'] as String? ?? '',
      variantId: v['id'] as String?,
      sku: v['sku'] as String? ?? '',
      price: v['price'] as String? ?? '',
      media: _list(j['media'])
          .map((m) => MediaRef(id: m['asset'].toString(), url: m['url'] as String? ?? ''))
          .toList(),
    );
  }

  final String id;
  final String name;
  final String status;
  final String approvalStatus;
  final String rejectionReason;
  final String description;
  final String? variantId;
  final String sku;
  final String price;
  final List<MediaRef> media;
}

class MediaRef {
  const MediaRef({required this.id, required this.url});

  final String id;
  final String url;
}

class StockRow {
  const StockRow({
    required this.variant,
    required this.product,
    required this.sku,
    required this.onHand,
    required this.reserved,
  });

  factory StockRow.fromJson(Map<String, dynamic> j) => StockRow(
    variant: j['variant'] as String,
    product: j['product'] as String,
    sku: j['sku'] as String,
    onHand: j['on_hand'] as int,
    reserved: j['reserved'] as int,
  );

  final String variant;
  final String product;
  final String sku;
  final int onHand;
  final int reserved;
}

class SellerOrder {
  const SellerOrder({
    required this.id,
    required this.number,
    required this.status,
    required this.subtotal,
    required this.commission,
    required this.earning,
    required this.paymentMethod,
    required this.createdAt,
    required this.lines,
    required this.address,
    required this.tracking,
  });

  factory SellerOrder.fromJson(Map<String, dynamic> j) => SellerOrder(
    id: j['id'] as String,
    number: j['number'] as String,
    status: j['status'] as String,
    subtotal: j['subtotal'] as String,
    commission: j['commission_total'] as String,
    earning: j['earning_total'] as String,
    paymentMethod: j['payment_method'] as String? ?? '',
    createdAt: DateTime.parse(j['created_at'] as String),
    lines: _list(j['lines']),
    address: (j['shipping_address'] as Map?)?.cast<String, dynamic>() ?? const {},
    tracking: (j['tracking'] as Map?)?.cast<String, dynamic>(),
  );

  final String id;
  final String number;
  final String status;
  final String subtotal;
  final String commission;
  final String earning;
  final String paymentMethod;
  final DateTime createdAt;
  final List<Map<String, dynamic>> lines;
  final Map<String, dynamic> address;
  final Map<String, dynamic>? tracking;
}

class Earnings {
  const Earnings({required this.balance, required this.entries});

  factory Earnings.fromJson(Map<String, dynamic> j) =>
      Earnings(balance: Balance.fromJson(_map(j['balance'])), entries: _list(j['entries']));

  final Balance balance;
  final List<Map<String, dynamic>> entries;
}

/// Courier names with known tracking pages (the server builds the tracking link).
const carriers = ['Delhivery', 'Blue Dart', 'DTDC', 'India Post', 'Ekart', 'Other'];

class SellerApi {
  SellerApi(this._client);

  final ApiClient _client;
  Dio get _dio => _client.dio;
  String _p(String rel) => _client.path(rel);

  Future<Map<String, dynamic>> profile() => _guard(() async {
    return _map((await _dio.get<Map<String, dynamic>>(_p('/profile'))).data);
  });

  Future<Dashboard> dashboard({int days = 30}) => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>(
      _p('/dashboard'),
      queryParameters: {'days': days},
    );
    return Dashboard.fromJson(res.data!);
  });

  Future<List<SellerProduct>> products() => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>(_p('/products'));
    return _list(res.data!['results']).map(SellerProduct.fromJson).toList();
  });

  /// Creates (no [id]) or replaces a simple physical product with one variant.
  Future<SellerProduct> saveProduct({
    String? id,
    String? variantId,
    required String name,
    required String sku,
    required String price,
    required String description,
    required bool active,
    required List<String> mediaIds,
  }) => _guard(() async {
    final body = {
      'name': name,
      'type': 'simple',
      'fulfilment': 'physical',
      'status': active ? 'active' : 'draft',
      'description': description,
      'variants': [
        {'id': ?variantId, 'sku': sku, 'price': price},
      ],
      'media': [
        for (final m in mediaIds) {'asset': m, 'alt': name},
      ],
    };
    final res = id == null
        ? await _dio.post<Map<String, dynamic>>(_p('/products'), data: body)
        : await _dio.put<Map<String, dynamic>>(_p('/products/$id'), data: body);
    return SellerProduct.fromJson(res.data!);
  });

  Future<MediaRef> uploadImage(List<int> bytes, String filename) => _guard(() async {
    final form = FormData.fromMap({'file': MultipartFile.fromBytes(bytes, filename: filename)});
    final res = await _dio.post<Map<String, dynamic>>(_p('/media'), data: form);
    return MediaRef(id: res.data!['id'].toString(), url: res.data!['url'] as String);
  });

  Future<List<StockRow>> stock() => _guard(() async {
    final res = await _dio.get<List<dynamic>>(_p('/stock'));
    return _list(res.data).map(StockRow.fromJson).toList();
  });

  Future<void> adjustStock(String variant, int change, String reason) => _guard(() async {
    await _dio.post<void>(
      _p('/stock'),
      data: {'variant': variant, 'quantity_change': change, 'reason': reason},
    );
  });

  Future<List<SellerOrder>> orders({String? status}) => _guard(() async {
    final res = await _dio.get<Map<String, dynamic>>(
      _p('/orders'),
      queryParameters: {'status': ?status},
    );
    return _list(res.data!['results']).map(SellerOrder.fromJson).toList();
  });

  Future<SellerOrder> order(String id) => _guard(() async {
    return SellerOrder.fromJson((await _dio.get<Map<String, dynamic>>(_p('/orders/$id'))).data!);
  });

  Future<SellerOrder> act(String id, String action, [Map<String, dynamic>? body]) =>
      _guard(() async {
        final res = await _dio.post<Map<String, dynamic>>(
          _p('/orders/$id/$action'),
          data: body ?? const {},
        );
        return SellerOrder.fromJson(res.data!);
      });

  Future<Earnings> earnings() => _guard(() async {
    return Earnings.fromJson((await _dio.get<Map<String, dynamic>>(_p('/earnings'))).data!);
  });

  Future<List<Map<String, dynamic>>> payouts() => _guard(() async {
    return _list((await _dio.get<List<dynamic>>(_p('/payouts'))).data);
  });
}

final sellerApiProvider = Provider<SellerApi>((ref) => SellerApi(ref.watch(apiClientProvider)));
