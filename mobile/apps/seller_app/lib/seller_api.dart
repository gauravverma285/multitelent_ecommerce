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
    this.inPayout = '0.00',
  });

  factory Balance.fromJson(Map<String, dynamic> j) => Balance(
    available: j['available'] as String,
    held: j['held'] as String,
    paidOut: j['paid_out'] as String,
    lifetime: j['lifetime_earnings'] as String,
    inPayout: (j['in_payout'] as String?) ?? '0.00',
  );

  final String available;
  final String held;

  /// Proposed, approved or being paid (already out of [available]).
  final String inPayout;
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

  /// Booked through a courier account (not entered by hand).
  bool get isCourier => tracking?['is_courier'] == true;

  /// The courier has not collected the parcel yet, so the booking can still be cancelled.
  bool get awaitingPickup => isCourier && tracking?['status'] == 'pending_pickup';

  /// The courier's scans, newest first.
  List<Map<String, dynamic>> get trackingEvents => _list(tracking?['events']);
}

/// A courier account form field, described by the server's provider registry (shared with the
/// store admin), so the app needs no change when a provider adds a field.
class IntegrationField {
  const IntegrationField({
    required this.name,
    required this.label,
    required this.secret,
    required this.required,
    required this.help,
    required this.kind,
    required this.choices,
    required this.maxLength,
  });

  factory IntegrationField.fromJson(Map<String, dynamic> j) => IntegrationField(
    name: j['name'] as String,
    label: j['label'] as String,
    secret: j['secret'] as bool? ?? false,
    required: j['required'] as bool? ?? false,
    help: j['help'] as String? ?? '',
    kind: j['kind'] as String? ?? 'text',
    choices: [
      for (final c in (j['choices'] as List?) ?? const [])
        (value: '${(c as List)[0]}', label: '${c[1]}'),
    ],
    maxLength: j['max_length'] as int? ?? 500,
  );

  final String name;
  final String label;
  final bool secret;
  final bool required;
  final String help;

  /// text, email, password, number, choice or bool
  final String kind;
  final List<({String value, String label})> choices;
  final int maxLength;
}

class CourierProvider {
  const CourierProvider({
    required this.code,
    required this.name,
    required this.description,
    required this.modes,
    required this.credentials,
    required this.settings,
    required this.setupNotes,
  });

  factory CourierProvider.fromJson(Map<String, dynamic> j) => CourierProvider(
    code: j['code'] as String,
    name: j['name'] as String,
    description: j['description'] as String? ?? '',
    modes: [
      for (final m in (j['modes'] as List?) ?? const ['live']) '$m',
    ],
    credentials: _list(j['credentials']).map(IntegrationField.fromJson).toList(),
    settings: _list(j['settings']).map(IntegrationField.fromJson).toList(),
    setupNotes: [for (final n in (j['setup_notes'] as List?) ?? const []) '$n'],
  );

  final String code;
  final String name;
  final String description;
  final List<String> modes;
  final List<IntegrationField> credentials;
  final List<IntegrationField> settings;
  final List<String> setupNotes;
}

/// One of the seller's own courier accounts. Saved secrets are never sent back: [secretsSet]
/// says which ones are stored.
class CourierAccount {
  const CourierAccount({
    required this.id,
    required this.provider,
    required this.providerName,
    required this.label,
    required this.mode,
    required this.status,
    required this.values,
    required this.secretsSet,
    required this.settings,
    required this.lastCheckOk,
    required this.lastCheckMessage,
    required this.unreadable,
  });

  factory CourierAccount.fromJson(Map<String, dynamic> j) {
    final creds = _list(j['credentials']);
    return CourierAccount(
      id: j['id'] as String,
      provider: j['provider'] as String,
      providerName: j['provider_name'] as String? ?? j['provider'] as String,
      label: j['label'] as String? ?? '',
      mode: j['mode'] as String? ?? 'live',
      status: j['status'] as String? ?? 'draft',
      values: {
        for (final c in creds)
          if (c['secret'] != true) c['name'] as String: c['value'] as String? ?? '',
      },
      secretsSet: {
        for (final c in creds)
          if (c['secret'] == true && c['set'] == true) c['name'] as String,
      },
      settings: ((j['settings'] as Map?) ?? const {}).map((k, v) => MapEntry('$k', v)),
      lastCheckOk: j['last_check_ok'] as bool?,
      lastCheckMessage: j['last_check_message'] as String? ?? '',
      unreadable: j['credentials_unreadable'] as bool? ?? false,
    );
  }

  final String id;
  final String provider;
  final String providerName;
  final String label;
  final String mode;

  /// draft, active, disabled or error
  final String status;
  final Map<String, String> values;
  final Set<String> secretsSet;
  final Map<String, dynamic> settings;
  final bool? lastCheckOk;
  final String lastCheckMessage;
  final bool unreadable;

  bool get isOn => status == 'active' || status == 'error';
}

/// A courier account the seller can book an order with ("store" is the store's own account).
class CourierOption {
  const CourierOption({
    required this.account,
    required this.label,
    required this.provider,
    required this.ready,
    required this.note,
  });

  factory CourierOption.fromJson(Map<String, dynamic> j) => CourierOption(
    account: j['account'] as String,
    label: j['label'] as String,
    provider: j['provider'] as String,
    ready: j['ready'] as bool? ?? false,
    note: j['note'] as String? ?? '',
  );

  final String account;
  final String label;
  final String provider;
  final bool ready;
  final String note;
}

class CourierRate {
  const CourierRate({
    required this.code,
    required this.name,
    required this.charge,
    this.estimatedDays,
    this.etd = '',
  });

  factory CourierRate.fromJson(Map<String, dynamic> j) => CourierRate(
    code: j['code'] as String,
    name: j['name'] as String,
    charge: j['charge'] as String,
    estimatedDays: j['estimated_days'] as int?,
    etd: j['etd'] as String? ?? '',
  );

  final String code;
  final String name;
  final String charge;
  final int? estimatedDays;
  final String etd;

  String get eta => estimatedDays != null
      ? '$estimatedDays day${estimatedDays == 1 ? '' : 's'}'
      : (etd.isNotEmpty ? etd : 'No estimate');
}

class CourierQuote {
  const CourierQuote({required this.rates, required this.weightG, required this.codAmount});

  factory CourierQuote.fromJson(Map<String, dynamic> j) => CourierQuote(
    rates: _list(j['rates']).map(CourierRate.fromJson).toList(),
    weightG: (_map(j['parcel'])['weight_g'] as int?) ?? 0,
    codAmount: j['cod_amount'] as String? ?? '0.00',
  );

  final List<CourierRate> rates;
  final int weightG;
  final String codAmount;

  bool get collects => (double.tryParse(codAmount) ?? 0) > 0;
}

/// The parcel part of a courier rates or booking request: empty sizes use the account's
/// default box.
Map<String, dynamic> parcelBody({
  required String account,
  String weightG = '',
  String lengthCm = '',
  String widthCm = '',
  String heightCm = '',
}) {
  int? whole(String v) {
    final n = int.tryParse(v.trim());
    return n != null && n > 0 ? n : null;
  }

  return {
    'account': account,
    'weight_g': ?whole(weightG),
    'length_cm': ?whole(lengthCm),
    'width_cm': ?whole(widthCm),
    'height_cm': ?whole(heightCm),
  };
}

/// Where automatic payouts go: the bank account given when applying, or a UPI id.
class PayoutDetails {
  const PayoutDetails({
    required this.method,
    required this.bankAccountName,
    required this.bankIfsc,
    required this.bankAccount,
    required this.upiId,
    required this.destination,
    required this.locked,
  });

  factory PayoutDetails.fromJson(Map<String, dynamic> j) => PayoutDetails(
    method: j['method'] as String,
    bankAccountName: j['bank_account_name'] as String,
    bankIfsc: j['bank_ifsc'] as String,
    bankAccount: j['bank_account'] as String,
    upiId: j['upi_id'] as String,
    destination: j['destination'] as String,
    locked: j['locked'] as bool? ?? false,
  );

  final String method; // bank or upi
  final String bankAccountName;
  final String bankIfsc;
  final String bankAccount; // masked
  final String upiId; // masked
  final String destination;

  /// A payout is approved or being paid: details cannot change until it finishes.
  final bool locked;
}

/// Body for saving payout details. The account number is sent only when typed (it is never
/// shown back); changing the bank needs it.
Map<String, dynamic> payoutDetailsBody({
  required String method,
  String name = '',
  String ifsc = '',
  String accountNumber = '',
  String upiId = '',
}) => method == 'upi'
    ? {'method': 'upi', 'upi_id': upiId.trim()}
    : {
        'method': 'bank',
        'bank_account_name': name.trim(),
        'bank_ifsc': ifsc.trim().toUpperCase(),
        if (accountNumber.replaceAll(RegExp(r'\s'), '').isNotEmpty)
          'bank_account_number': accountNumber.replaceAll(RegExp(r'\s'), ''),
      };

const payoutStatusLabels = {
  'proposed': 'Proposed',
  'approved': 'Approved',
  'processing': 'Being paid',
  'processed': 'Paid',
  'reversed': 'Returned by the bank',
  'failed': 'Failed',
  'cancelled': 'Cancelled',
};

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

  // Courier accounts (the seller's own) -------------------------------------------------

  Future<List<CourierProvider>> courierProviders() => _guard(() async {
    final res = await _dio.get<List<dynamic>>(_p('/integrations/providers'));
    return _list(res.data)
        .where((p) => p['kind'] == 'courier')
        .map(CourierProvider.fromJson)
        .toList();
  });

  Future<List<CourierAccount>> courierAccounts() => _guard(() async {
    final res = await _dio.get<List<dynamic>>(_p('/integrations/accounts'));
    return _list(res.data)
        .where((a) => a['kind'] == 'courier')
        .map(CourierAccount.fromJson)
        .toList();
  });

  /// Creates (no [id]) or updates an account. Empty secrets are left out, so saved ones stay.
  Future<CourierAccount> saveCourierAccount({
    String? id,
    required String provider,
    required String label,
    required String mode,
    required Map<String, String> credentials,
    required Map<String, dynamic> settings,
  }) => _guard(() async {
    final body = {
      if (id == null) 'provider': provider,
      'label': label,
      'mode': mode,
      'credentials': {
        for (final e in credentials.entries)
          if (e.value.isNotEmpty) e.key: e.value,
      },
      'settings': settings,
    };
    final res = id == null
        ? await _dio.post<Map<String, dynamic>>(_p('/integrations/accounts'), data: body)
        : await _dio.patch<Map<String, dynamic>>(_p('/integrations/accounts/$id'), data: body);
    return CourierAccount.fromJson(res.data!);
  });

  Future<CourierAccount> testCourierAccount(String id) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(_p('/integrations/accounts/$id/test'));
    return CourierAccount.fromJson(res.data!);
  });

  Future<CourierAccount> enableCourierAccount(String id, bool enabled) => _guard(() async {
    final res = await _dio.patch<Map<String, dynamic>>(
      _p('/integrations/accounts/$id'),
      data: {'enabled': enabled},
    );
    return CourierAccount.fromJson(res.data!);
  });

  Future<void> deleteCourierAccount(String id) => _guard(() async {
    await _dio.delete<void>(_p('/integrations/accounts/$id'));
  });

  // Booking a courier for an order -------------------------------------------------------

  Future<List<CourierOption>> courierOptions() => _guard(() async {
    final res = await _dio.get<List<dynamic>>(_p('/orders/courier-options'));
    return _list(res.data).map(CourierOption.fromJson).toList();
  });

  Future<CourierQuote> courierRates(String orderId, Map<String, dynamic> parcel) =>
      _guard(() async {
        final res = await _dio.post<Map<String, dynamic>>(
          _p('/orders/$orderId/courier-rates'),
          data: parcel,
        );
        return CourierQuote.fromJson(res.data!);
      });

  Future<String> courierLabel(String orderId) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(_p('/orders/$orderId/courier-label'));
    return res.data!['url'] as String;
  });

  Future<Earnings> earnings() => _guard(() async {
    return Earnings.fromJson((await _dio.get<Map<String, dynamic>>(_p('/earnings'))).data!);
  });

  Future<List<Map<String, dynamic>>> payouts() => _guard(() async {
    return _list((await _dio.get<List<dynamic>>(_p('/payouts'))).data);
  });

  Future<PayoutDetails> payoutDetails() => _guard(() async {
    return PayoutDetails.fromJson(
      (await _dio.get<Map<String, dynamic>>(_p('/payout-details'))).data!,
    );
  });

  Future<PayoutDetails> savePayoutDetails(Map<String, dynamic> body) => _guard(() async {
    return PayoutDetails.fromJson(
      (await _dio.put<Map<String, dynamic>>(_p('/payout-details'), data: body)).data!,
    );
  });
}

final sellerApiProvider = Provider<SellerApi>((ref) => SellerApi(ref.watch(apiClientProvider)));
