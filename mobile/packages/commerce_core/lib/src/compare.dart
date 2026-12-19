import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'providers.dart';

/// Product comparison (Phase 14, module `comparison`): up to [maxCompare] products chosen on the
/// device (one list per store), compared with `GET /api/v1/store/compare?ids=`. The table rules
/// match the website: price, rating, stock, then every attribute any product has in the store's
/// order; a row "differs" when its values are not all the same.
const maxCompare = 4;
const compareModule = 'comparison';
const emptyValue = '—';

final _id = RegExp(r'^[0-9a-f-]{36}$');

/// Adds or removes [id]. Adding a fifth is refused ([full]) and the list is unchanged.
({List<String> ids, bool full}) toggleCompare(List<String> ids, String id) {
  if (ids.contains(id)) {
    return (
      ids: [
        for (final x in ids)
          if (x != id) x,
      ],
      full: false,
    );
  }
  if (ids.length >= maxCompare) return (ids: [...ids], full: true);
  return (ids: [...ids, id], full: false);
}

/// Stored JSON to ids (malformed values dropped, each id once, at most [maxCompare]).
List<String> parseCompareIds(String? raw) {
  try {
    final value = jsonDecode(raw ?? '[]');
    if (value is! List) return const [];
    final out = <String>[];
    for (final v in value) {
      if (v is String && _id.hasMatch(v) && !out.contains(v)) out.add(v);
    }
    return out.take(maxCompare).toList();
  } on FormatException {
    return const [];
  }
}

abstract class CompareStore {
  Future<List<String>> read();
  Future<void> write(List<String> ids);
}

class SecureCompareStore implements CompareStore {
  SecureCompareStore({required String tenantHost, FlutterSecureStorage? storage})
    : _key = 'compare.$tenantHost',
      _storage = storage ?? const FlutterSecureStorage();

  final String _key;
  final FlutterSecureStorage _storage;

  @override
  Future<List<String>> read() async => parseCompareIds(await _storage.read(key: _key));

  @override
  Future<void> write(List<String> ids) =>
      ids.isEmpty ? _storage.delete(key: _key) : _storage.write(key: _key, value: jsonEncode(ids));
}

/// For tests and previews.
class InMemoryCompareStore implements CompareStore {
  InMemoryCompareStore([List<String> ids = const []]) : ids = [...ids];

  List<String> ids;

  @override
  Future<List<String>> read() async => [...ids];

  @override
  Future<void> write(List<String> ids) async => this.ids = [...ids];
}

final compareStoreProvider = Provider<CompareStore>(
  (ref) => SecureCompareStore(tenantHost: ref.watch(tenantConfigProvider).tenantHost),
);

/// The chosen product ids (loaded from the device, saved on every change).
class CompareIds extends Notifier<List<String>> {
  @override
  List<String> build() {
    _load();
    return const [];
  }

  Future<void> _load() async {
    final ids = await ref.read(compareStoreProvider).read();
    if (ref.mounted && ids.isNotEmpty) state = ids;
  }

  /// False when the list is full (nothing changes).
  bool toggle(String id) {
    final next = toggleCompare(state, id);
    if (next.full) return false;
    state = next.ids;
    ref.read(compareStoreProvider).write(next.ids);
    return true;
  }

  void clear() {
    state = const [];
    ref.read(compareStoreProvider).write(const []);
  }
}

final compareIdsProvider = NotifierProvider<CompareIds, List<String>>(CompareIds.new);

class CompareProduct {
  const CompareProduct({
    required this.id,
    required this.name,
    required this.slug,
    required this.availability,
    this.brand = '',
    this.imageUrl,
    this.priceMin,
    this.priceMax,
    this.rating,
    this.reviewCount = 0,
    this.variantId,
    this.values = const {},
  });

  factory CompareProduct.fromJson(Map<String, dynamic> j) => CompareProduct(
    id: j['id'] as String,
    name: j['name'] as String,
    slug: j['slug'] as String,
    brand: j['brand'] as String? ?? '',
    imageUrl: j['image_url'] as String?,
    priceMin: j['price_min'] as String?,
    priceMax: j['price_max'] as String?,
    availability: j['availability'] as String? ?? 'in_stock',
    rating: (j['rating'] as num?)?.toDouble(),
    reviewCount: j['review_count'] as int? ?? 0,
    variantId: j['variant_id'] as String?,
    values: {for (final e in ((j['values'] as Map?) ?? const {}).entries) '${e.key}': '${e.value}'},
  );

  final String id;
  final String name;
  final String slug;
  final String brand;
  final String? imageUrl;
  final String? priceMin;
  final String? priceMax;
  final String availability;
  final double? rating;
  final int reviewCount;

  /// Set when the product can be added to the cart without choosing options.
  final String? variantId;
  final Map<String, String> values;
}

class CompareData {
  const CompareData({required this.products, required this.attributes});

  factory CompareData.fromJson(Map<String, dynamic> j) => CompareData(
    products: [
      for (final p in (j['products'] as List?) ?? const [])
        CompareProduct.fromJson((p as Map).cast<String, dynamic>()),
    ],
    attributes: [
      for (final a in (j['attributes'] as List?) ?? const [])
        (code: '${(a as Map)['code']}', name: '${a['name']}'),
    ],
  );

  final List<CompareProduct> products;
  final List<({String code, String name})> attributes;
}

class CompareRow {
  const CompareRow({
    required this.key,
    required this.label,
    required this.cells,
    required this.differs,
  });

  final String key;
  final String label;
  final List<String> cells;
  final bool differs;
}

const _stock = {
  'in_stock': 'In stock',
  'low_stock': 'Only a few left',
  'out_of_stock': 'Out of stock',
};

String compareRating(CompareProduct p) {
  if (p.rating == null || p.reviewCount == 0) return 'No reviews yet';
  return '${p.rating!.toStringAsFixed(1)} ★ (${p.reviewCount} '
      '${p.reviewCount == 1 ? 'review' : 'reviews'})';
}

/// The table's rows; [price] formats a price (the app's own currency format).
List<CompareRow> compareRows(CompareData data, String Function(String? amount) price) {
  final ps = data.products;
  CompareRow row(String key, String label, List<String> cells) => CompareRow(
    key: key,
    label: label,
    cells: cells,
    differs: ps.length > 1 && cells.toSet().length > 1,
  );
  String priceOf(CompareProduct p) {
    if (p.priceMin == null) return emptyValue;
    if (p.priceMax != null && p.priceMax != p.priceMin) {
      return '${price(p.priceMin)} – ${price(p.priceMax)}';
    }
    return price(p.priceMin);
  }

  return [
    row('price', 'Price', [for (final p in ps) priceOf(p)]),
    row('rating', 'Rating', [for (final p in ps) compareRating(p)]),
    row('stock', 'Stock', [for (final p in ps) _stock[p.availability] ?? p.availability]),
    for (final a in data.attributes)
      row('attr:${a.code}', a.name, [for (final p in ps) p.values[a.code] ?? emptyValue]),
  ];
}

class CompareRepository {
  CompareRepository(this._client);

  final ApiClient _client;

  Future<CompareData> compare(List<String> ids) async {
    if (ids.isEmpty) return const CompareData(products: [], attributes: []);
    try {
      final res = await _client.dio.get<Map<String, dynamic>>(
        '/api/v1/store/compare',
        queryParameters: {'ids': ids.join(',')},
      );
      return CompareData.fromJson(res.data!);
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}

final compareRepositoryProvider = Provider<CompareRepository>(
  (ref) => CompareRepository(ref.watch(apiClientProvider)),
);

/// The comparison of the chosen products (re-read when the choice changes).
final compareDataProvider = FutureProvider<CompareData>(
  (ref) => ref.watch(compareRepositoryProvider).compare(ref.watch(compareIdsProvider)),
);
