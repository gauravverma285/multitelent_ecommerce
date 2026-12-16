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

/// One sellable variant. Fields the app does not edit (barcode, weight, variant photos...) are
/// kept in [extra] and sent back unchanged.
class VariantRow {
  const VariantRow({
    this.id,
    required this.sku,
    required this.price,
    this.compareAtPrice = '',
    this.options = const {},
    this.isActive = true,
    this.extra = const {},
  });

  factory VariantRow.fromJson(Map<String, dynamic> j) => VariantRow(
    id: j['id'] as String?,
    sku: j['sku'] as String? ?? '',
    price: j['price'] as String? ?? '',
    compareAtPrice: j['compare_at_price'] as String? ?? '',
    options: ((j['options'] as Map?) ?? const {}).map((k, v) => MapEntry('$k', '$v')),
    isActive: j['is_active'] as bool? ?? true,
    extra: {
      for (final e in j.entries)
        if (!_edited.contains(e.key)) e.key: e.value,
    },
  );

  static const _edited = {'id', 'sku', 'price', 'compare_at_price', 'options', 'is_active'};

  final String? id;
  final String sku;
  final String price;
  final String compareAtPrice;
  final Map<String, String> options;
  final bool isActive;
  final Map<String, dynamic> extra;

  /// Identifies the option combination, e.g. `color=red|size=m`.
  String get optionKey => (options.entries.toList()..sort((a, b) => a.key.compareTo(b.key)))
      .map((e) => '${e.key}=${e.value}')
      .join('|');

  VariantRow copyWith({String? sku, String? price, String? compareAtPrice, bool? isActive}) =>
      VariantRow(
        id: id,
        sku: sku ?? this.sku,
        price: price ?? this.price,
        compareAtPrice: compareAtPrice ?? this.compareAtPrice,
        options: options,
        isActive: isActive ?? this.isActive,
        extra: extra,
      );

  Map<String, dynamic> toJson() => {
    ...extra,
    'id': ?id,
    'sku': sku,
    'price': price,
    'compare_at_price': compareAtPrice.isEmpty ? null : compareAtPrice,
    'options': options,
    'is_active': isActive,
  };
}

class SellerProduct {
  const SellerProduct({
    required this.id,
    required this.name,
    required this.status,
    required this.approvalStatus,
    required this.rejectionReason,
    required this.description,
    required this.media,
    this.type = 'simple',
    this.primaryCategory,
    this.categories = const [],
    this.attributes = const {},
    this.variantAttributes = const [],
    this.variants = const [],
  });

  factory SellerProduct.fromJson(Map<String, dynamic> j) => SellerProduct(
    id: j['id'] as String,
    name: j['name'] as String,
    status: j['status'] as String,
    approvalStatus: j['approval_status'] as String,
    rejectionReason: j['rejection_reason'] as String? ?? '',
    description: j['description'] as String? ?? '',
    media: _list(j['media'])
        .map((m) => MediaRef(id: m['asset'].toString(), url: m['url'] as String? ?? ''))
        .toList(),
    type: j['type'] as String? ?? 'simple',
    primaryCategory: j['primary_category'] as String?,
    categories: [for (final c in (j['categories'] as List?) ?? const []) '$c'],
    attributes: (j['attributes'] as Map?)?.cast<String, dynamic>() ?? const {},
    variantAttributes: [for (final c in (j['variant_attributes'] as List?) ?? const []) '$c'],
    variants: _list(j['variants']).map(VariantRow.fromJson).toList(),
  );

  final String id;
  final String name;
  final String status;
  final String approvalStatus;
  final String rejectionReason;
  final String description;
  final List<MediaRef> media;
  final String type;
  final String? primaryCategory;
  final List<String> categories;
  final Map<String, dynamic> attributes;
  final List<String> variantAttributes;
  final List<VariantRow> variants;

  bool get hasVariants => type == 'variable';
  VariantRow? get _first => variants.isEmpty ? null : variants.first;
  String? get variantId => _first?.id;
  String get sku => _first?.sku ?? '';

  /// The lowest active price ("from" price for products with variants).
  String get price {
    final prices = [
      for (final v in variants)
        if (v.isActive) double.tryParse(v.price),
    ].whereType<double>().toList()..sort();
    return prices.isEmpty ? (_first?.price ?? '') : prices.first.toStringAsFixed(2);
  }
}

class CategoryOption {
  const CategoryOption({required this.id, required this.name, required this.depth});

  factory CategoryOption.fromJson(Map<String, dynamic> j) =>
      CategoryOption(id: j['id'] as String, name: j['name'] as String, depth: j['depth'] as int);

  final String id;
  final String name;
  final int depth;
}

/// A store attribute that applies to a category: an option products can vary by (Size,
/// Colour) when [isVariant], or a detail every product in the category must give.
class CategoryAttribute {
  const CategoryAttribute({
    required this.code,
    required this.name,
    required this.type,
    required this.isVariant,
    required this.isRequired,
    required this.options,
  });

  factory CategoryAttribute.fromJson(Map<String, dynamic> j) => CategoryAttribute(
    code: j['code'] as String,
    name: j['name'] as String,
    type: j['type'] as String,
    isVariant: j['is_variant'] as bool,
    isRequired: j['is_required'] as bool,
    options: [
      for (final o in _list(j['options']))
        (value: o['value'] as String, label: o['label'] as String),
    ],
  );

  final String code;
  final String name;
  final String type;
  final bool isVariant;
  final bool isRequired;
  final List<({String value, String label})> options;

  String labelOf(String value) =>
      options.where((o) => o.value == value).firstOrNull?.label ?? value;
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

/// Rows kept from before and freshly generated rows may both say they are the default.
List<Map<String, dynamic>> _oneDefault(List<Map<String, dynamic>> rows) {
  var seen = false;
  for (final r in rows) {
    final isDefault = r['is_default'] == true && !seen;
    seen = seen || isDefault;
    r['is_default'] = isDefault;
  }
  return rows;
}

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

  Future<List<CategoryOption>> categories() => _guard(() async {
    final res = await _dio.get<List<dynamic>>(_p('/categories'));
    return _list(res.data).map(CategoryOption.fromJson).toList();
  });

  Future<List<CategoryAttribute>> categoryAttributes(String category) => _guard(() async {
    final res = await _dio.get<List<dynamic>>(
      _p('/category-attributes'),
      queryParameters: {'category': category},
    );
    return _list(res.data).map(CategoryAttribute.fromJson).toList();
  });

  /// Rows for every combination of the chosen option values (nothing is saved).
  Future<List<VariantRow>> variantMatrix({
    required String name,
    required String price,
    required String category,
    required Map<String, List<String>> options,
  }) => _guard(() async {
    final res = await _dio.post<List<dynamic>>(
      _p('/products/variant-matrix'),
      data: {
        'name': name,
        'price': price,
        'categories': [category],
        'options': options,
      },
    );
    return _list(res.data).map(VariantRow.fromJson).toList();
  });

  /// Creates (no [id]) or replaces a physical product. With [variantAttributes] it is a product
  /// with variants (one row per option combination); otherwise [variants] holds its one row.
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
  }) => _guard(() async {
    final body = {
      'name': name,
      'type': variantAttributes.isEmpty ? 'simple' : 'variable',
      'fulfilment': 'physical',
      'status': active ? 'active' : 'draft',
      'description': description,
      'primary_category': primaryCategory,
      'categories': [
        for (final c in categories)
          if (c != primaryCategory) c,
      ],
      'attributes': attributes,
      'variant_attributes': variantAttributes,
      'variants': _oneDefault([
        for (final v in variants)
          variantAttributes.isEmpty ? (v.toJson()..remove('options')) : v.toJson(),
      ]),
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
