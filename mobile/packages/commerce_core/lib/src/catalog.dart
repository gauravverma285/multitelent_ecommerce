/// Catalog, published home page, wishlist and addresses (Phase 7).
/// Models mirror web/packages/api-client/openapi/store.yaml.
library;

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'providers.dart';

Future<T> _guard<T>(Future<T> Function() call) async {
  try {
    return await call();
  } on DioException catch (e) {
    throw ApiException.fromDio(e);
  }
}

String _s(Object? v) => v is String ? v : '';

enum Availability {
  inStock,
  lowStock,
  outOfStock;

  static Availability parse(Object? v) => switch (v) {
    'low_stock' => Availability.lowStock,
    'out_of_stock' => Availability.outOfStock,
    _ => Availability.inStock,
  };

  String get label => switch (this) {
    Availability.inStock => 'In stock',
    Availability.lowStock => 'Only a few left',
    Availability.outOfStock => 'Out of stock',
  };
}

class Category {
  const Category({
    required this.id,
    required this.name,
    required this.slug,
    this.parent,
    this.imageUrl,
  });

  factory Category.fromJson(Map<String, dynamic> j) => Category(
    id: j['id'] as String,
    name: j['name'] as String,
    slug: j['slug'] as String,
    parent: j['parent'] as String?,
    imageUrl: j['image_url'] as String?,
  );

  final String id;
  final String name;
  final String slug;
  final String? parent;
  final String? imageUrl;
}

class ProductCard {
  const ProductCard({
    required this.id,
    required this.name,
    required this.slug,
    required this.priceMin,
    required this.priceMax,
    required this.availability,
    this.compareAtPrice,
    this.imageUrl,
    this.imageSrcset = '',
  });

  factory ProductCard.fromJson(Map<String, dynamic> j) => ProductCard(
    id: j['id'] as String,
    name: j['name'] as String,
    slug: j['slug'] as String,
    priceMin: j['price_min'] as String?,
    priceMax: j['price_max'] as String?,
    compareAtPrice: j['compare_at_price'] as String?,
    imageUrl: j['image_url'] as String?,
    imageSrcset: j['image_srcset'] as String? ?? '',
    availability: Availability.parse(j['availability']),
  );

  final String id;
  final String name;
  final String slug;
  final String? priceMin;
  final String? priceMax;
  final String? compareAtPrice;
  final String? imageUrl;

  /// Smaller copies (`url 320w, url 640w, …`); empty until the server has built them.
  final String imageSrcset;
  final Availability availability;

  /// The smallest image at least [pixels] wide (or the original).
  String? imageFor(int pixels) =>
      imageUrl == null ? null : pickFromSrcset(imageSrcset, imageUrl!, pixels);
}

/// From a `srcset` (`url 320w, url 640w, …`), the smallest candidate at least [pixels] wide, else
/// the widest one; [fallback] when the set is empty or malformed.
String pickFromSrcset(String srcset, String fallback, int pixels) {
  final candidates = <(int, String)>[];
  for (final part in srcset.split(',')) {
    final bits = part.trim().split(RegExp(r'\s+'));
    if (bits.length != 2 || !bits[1].endsWith('w')) continue;
    final w = int.tryParse(bits[1].substring(0, bits[1].length - 1));
    if (w != null && bits[0].isNotEmpty) candidates.add((w, bits[0]));
  }
  if (candidates.isEmpty) return fallback;
  candidates.sort((a, b) => a.$1.compareTo(b.$1));
  for (final c in candidates) {
    if (c.$1 >= pixels) return c.$2;
  }
  return candidates.last.$2;
}

class VariantOption {
  const VariantOption({required this.value, required this.label, this.swatch = ''});

  factory VariantOption.fromJson(Map<String, dynamic> j) => VariantOption(
    value: j['value'] as String,
    label: j['label'] as String,
    swatch: _s(j['swatch']),
  );

  final String value;
  final String label;
  final String swatch;
}

class VariantAttribute {
  const VariantAttribute({required this.code, required this.name, required this.options});

  factory VariantAttribute.fromJson(Map<String, dynamic> j) => VariantAttribute(
    code: j['code'] as String,
    name: j['name'] as String,
    options: [
      for (final o in j['options'] as List) VariantOption.fromJson(o as Map<String, dynamic>),
    ],
  );

  final String code;
  final String name;
  final List<VariantOption> options;
}

class ProductVariant {
  const ProductVariant({
    required this.id,
    required this.sku,
    required this.price,
    required this.options,
    required this.isDefault,
    required this.availability,
    required this.imageUrls,
    this.compareAtPrice,
  });

  factory ProductVariant.fromJson(Map<String, dynamic> j) => ProductVariant(
    id: j['id'] as String,
    sku: j['sku'] as String,
    price: j['price'] as String,
    compareAtPrice: j['compare_at_price'] as String?,
    options: (j['options'] as Map? ?? {}).cast<String, String>(),
    isDefault: j['is_default'] as bool? ?? false,
    availability: Availability.parse(j['availability']),
    imageUrls: [for (final u in j['image_urls'] as List? ?? []) u as String],
  );

  final String id;
  final String sku;
  final String price;
  final String? compareAtPrice;
  final Map<String, String> options;
  final bool isDefault;
  final Availability availability;
  final List<String> imageUrls;
}

/// A personalisation field the shopper fills in (engraving text, a name to print...).
class CustomizationField {
  const CustomizationField({
    required this.id,
    required this.label,
    required this.multiline,
    required this.isRequired,
    required this.maxLength,
  });

  factory CustomizationField.fromJson(Map<String, dynamic> j) => CustomizationField(
    id: j['id'] as String,
    label: j['label'] as String,
    multiline: j['kind'] == 'textarea',
    isRequired: j['is_required'] as bool? ?? false,
    maxLength: j['max_length'] as int? ?? 100,
  );

  final String id;
  final String label;
  final bool multiline;
  final bool isRequired;
  final int maxLength;

  /// Client-side check before adding to the cart; the server checks again.
  String? problem(String value) {
    final v = value.trim();
    if (isRequired && v.isEmpty) return '$label is required.';
    if (v.length > maxLength) return 'At most $maxLength characters.';
    if (!multiline && v.contains('\n')) return 'Use a single line.';
    return null;
  }
}

class ProductDetail {
  const ProductDetail({
    this.customizationFields = const [],
    required this.id,
    required this.name,
    required this.slug,
    required this.brand,
    required this.description,
    required this.media,
    required this.variantAttributes,
    required this.variants,
    required this.specifications,
    required this.availability,
  });

  factory ProductDetail.fromJson(Map<String, dynamic> j) => ProductDetail(
    id: j['id'] as String,
    name: j['name'] as String,
    slug: j['slug'] as String,
    brand: _s(j['brand']),
    description: _s(j['description']),
    // A copy about as wide as a phone screen, when the server has made smaller copies.
    media: [
      for (final m in j['media'] as List? ?? [])
        pickFromSrcset((m as Map)['srcset'] as String? ?? '', m['url'] as String, 1280),
    ],
    variantAttributes: [
      for (final a in j['variant_attributes'] as List? ?? [])
        VariantAttribute.fromJson(a as Map<String, dynamic>),
    ],
    variants: [
      for (final v in j['variants'] as List? ?? [])
        ProductVariant.fromJson(v as Map<String, dynamic>),
    ],
    specifications: [
      for (final s in j['specifications'] as List? ?? [])
        ((s as Map)['name'] as String, s['value'] as String),
    ],
    availability: Availability.parse(j['availability']),
    customizationFields: j['is_customizable'] == true
        ? [
            for (final c in j['customization_fields'] as List? ?? [])
              CustomizationField.fromJson(c as Map<String, dynamic>),
          ]
        : const [],
  );

  final List<CustomizationField> customizationFields;
  final String id;
  final String name;
  final String slug;
  final String brand;
  final String description;
  final List<String> media;
  final List<VariantAttribute> variantAttributes;
  final List<ProductVariant> variants;
  final List<(String, String)> specifications;
  final Availability availability;

  /// Variant matching every chosen option (null when the combination does not exist).
  ProductVariant? variantFor(Map<String, String> selection) {
    for (final v in variants) {
      if (variantAttributes.every((a) => v.options[a.code] == selection[a.code])) return v;
    }
    return null;
  }

  /// Start at the default sellable variant.
  Map<String, String> initialSelection() {
    ProductVariant? start;
    for (final v in variants) {
      if (v.isDefault && v.availability != Availability.outOfStock) start = v;
    }
    start ??= variants.where((v) => v.availability != Availability.outOfStock).firstOrNull;
    start ??= variants.firstOrNull;
    return {for (final a in variantAttributes) a.code: start?.options[a.code] ?? ''};
  }
}

/// A published builder section (rendered natively where supported, otherwise skipped).
class PageSection {
  const PageSection({
    required this.id,
    required this.type,
    required this.settings,
    this.blocks = const [],
  });

  factory PageSection.fromJson(Map<String, dynamic> j) => PageSection(
    id: j['id'] as String,
    type: j['type'] as String,
    settings: (j['settings'] as Map? ?? {}).cast<String, dynamic>(),
    blocks: [
      for (final b in (j['blocks'] as List?) ?? const [])
        if (b is Map && b['type'] is String)
          PageSection(
            id: '${b['id'] ?? ''}',
            type: b['type'] as String,
            settings: (b['settings'] as Map? ?? {}).cast<String, dynamic>(),
          ),
    ],
  );

  final String id;
  final String type;
  final Map<String, dynamic> settings;

  /// Nested blocks (columns, bento tiles), each with its own type and settings.
  final List<PageSection> blocks;

  String text(String key) => _s(settings[key]);

  int number(String key, int fallback) {
    final v = settings[key];
    return v is num ? v.toInt() : (int.tryParse('$v') ?? fallback);
  }

  bool flag(String key, {required bool fallback}) {
    final v = settings[key];
    return v is bool ? v : fallback;
  }

  /// A repeated field (slides, testimonials, logos) as a list of maps; anything else is skipped.
  List<PageItem> items(String key) => [
    for (final i in (settings[key] as List?) ?? const [])
      if (i is Map) PageItem(i.cast<String, dynamic>()),
  ];

  /// Same rules as the web renderer (packages/sections/src/catalog-queries.ts).
  Map<String, String>? productQuery() {
    final source = type == 'product_carousel' ? text('source') : '';
    final mode = switch (type) {
      'featured_products' => 'featured',
      'new_arrivals' => 'new_arrivals',
      'best_sellers' => 'best_sellers',
      'product_carousel' => switch (source) {
        'new_arrivals' => 'new_arrivals',
        'best_sellers' => 'best_sellers',
        _ => 'featured',
      },
      _ => null,
    };
    if (mode == null) return null;
    final limitRaw = settings['limit'];
    final limit = (limitRaw is num ? limitRaw.toInt() : (type == 'product_carousel' ? 10 : 8))
        .clamp(1, 24);
    final query = <String, String>{'page_size': '$limit'};
    final slug = RegExp(r'^[a-z0-9-]{1,200}$');
    final picked = mode == 'featured'
        ? text('products')
              .split(',')
              .map((s) => s.trim().toLowerCase())
              .where(slug.hasMatch)
              .take(24)
              .toList()
        : <String>[];
    if (picked.isNotEmpty) return query..['slugs'] = picked.join(',');
    final category = text('category').trim().toLowerCase();
    if (slug.hasMatch(category)) query['category'] = category;
    // Best sellers: most units sold in the last 90 days (unsold products are left out).
    return query..['sort'] = mode == 'best_sellers' ? 'best_selling' : 'newest';
  }
}

class PageItem {
  const PageItem(this.values);

  final Map<String, dynamic> values;

  String text(String key) => _s(values[key]);

  int number(String key, int fallback) {
    final v = values[key];
    return v is num ? v.toInt() : fallback;
  }
}

/// A builder video value. Stored values are normalised by the backend (`youtube:<id>`,
/// `vimeo:<id>`, `mp4:<https url>`); plain links are parsed the same way as on the web.
class VideoLink {
  const VideoLink._(this.provider, this.id);

  static VideoLink? parse(String raw) {
    var value = raw.trim();
    if (!RegExp(r'^(youtube|vimeo|mp4):').hasMatch(value)) {
      final url = Uri.tryParse(value);
      if (url == null || !url.hasScheme) return null;
      final host = url.host.toLowerCase();
      if (const {'youtube.com', 'www.youtube.com', 'm.youtube.com'}.contains(host)) {
        final m = RegExp(r'^/(?:embed|shorts)/([^/]+)').firstMatch(url.path);
        value = 'youtube:${url.queryParameters['v'] ?? m?.group(1) ?? ''}';
      } else if (host == 'youtu.be') {
        value = 'youtube:${url.path.replaceFirst('/', '')}';
      } else if (const {'vimeo.com', 'www.vimeo.com', 'player.vimeo.com'}.contains(host)) {
        value = 'vimeo:${url.pathSegments.where((p) => p.isNotEmpty).lastOrNull ?? ''}';
      } else if (url.scheme == 'https' && url.path.toLowerCase().endsWith('.mp4')) {
        value = 'mp4:$url';
      } else {
        return null;
      }
    }
    final i = value.indexOf(':');
    final provider = value.substring(0, i);
    final id = value.substring(i + 1);
    final ok = switch (provider) {
      'youtube' => RegExp(r'^[A-Za-z0-9_-]{11}$').hasMatch(id),
      'vimeo' => RegExp(r'^\d{6,12}$').hasMatch(id),
      'mp4' => id.startsWith('https://'),
      _ => false,
    };
    return ok ? VideoLink._(provider, id) : null;
  }

  final String provider;
  final String id;

  /// Where the video plays (opened outside the app).
  Uri get watchUrl => switch (provider) {
    'youtube' => Uri.parse('https://www.youtube.com/watch?v=$id'),
    'vimeo' => Uri.parse('https://vimeo.com/$id'),
    _ => Uri.parse(id),
  };

  /// YouTube's own preview image; other providers show a plain play tile.
  String? get thumbnailUrl =>
      provider == 'youtube' ? 'https://i.ytimg.com/vi/$id/hqdefault.jpg' : null;
}

class Address {
  const Address({
    required this.id,
    required this.fullName,
    required this.phone,
    required this.line1,
    required this.city,
    required this.state,
    required this.postalCode,
    required this.isDefault,
  });

  factory Address.fromJson(Map<String, dynamic> j) => Address(
    id: j['id'] as String,
    fullName: j['full_name'] as String,
    phone: j['phone'] as String,
    line1: j['line1'] as String,
    city: j['city'] as String,
    state: j['state'] as String,
    postalCode: j['postal_code'] as String,
    isDefault: j['is_default_shipping'] as bool? ?? false,
  );

  final String id;
  final String fullName;
  final String phone;
  final String line1;
  final String city;
  final String state;
  final String postalCode;
  final bool isDefault;
}

class CatalogRepository {
  CatalogRepository(this._client);

  final ApiClient _client;
  static const _p = '/api/v1/store';

  Future<List<Category>> categories() => _guard(() async {
    final res = await _client.dio.get<List<dynamic>>('$_p/catalog/categories');
    return [for (final c in res.data!) Category.fromJson(c as Map<String, dynamic>)];
  });

  Future<List<ProductCard>> products(Map<String, String> query) => _guard(() async {
    final res = await _client.dio.get<Map<String, dynamic>>(
      '$_p/catalog/products',
      queryParameters: query,
    );
    return [
      for (final p in res.data!['results'] as List) ProductCard.fromJson(p as Map<String, dynamic>),
    ];
  });

  Future<ProductDetail> product(String slug) => _guard(() async {
    final res = await _client.dio.get<Map<String, dynamic>>(
      '$_p/catalog/products/${Uri.encodeComponent(slug)}',
    );
    return ProductDetail.fromJson(res.data!);
  });

  /// Sections of the published home page, or null when none is published.
  /// Newsletter sign-up (the same endpoint as the web section).
  Future<void> subscribe(String email) =>
      _guard(() => _client.dio.post<void>('$_p/newsletter', data: {'email': email}));

  Future<List<PageSection>?> homeSections() async {
    try {
      final res = await _client.dio.get<Map<String, dynamic>>('$_p/pages/home');
      final content = res.data!['content'] as Map<String, dynamic>;
      return [
        for (final s in content['sections'] as List)
          PageSection.fromJson(s as Map<String, dynamic>),
      ];
    } on DioException catch (e) {
      if (e.response?.statusCode == 404) return null;
      throw ApiException.fromDio(e);
    }
  }
}

class AccountRepository {
  AccountRepository(this._client);

  final ApiClient _client;
  static const _p = '/api/v1/store/account';

  Future<List<ProductCard>> wishlist() => _guard(() async {
    final res = await _client.dio.get<List<dynamic>>('$_p/wishlist');
    return [
      for (final i in res.data!)
        ProductCard.fromJson((i as Map)['product'] as Map<String, dynamic>),
    ];
  });

  Future<void> addToWishlist(String slug) =>
      _guard(() => _client.dio.post<void>('$_p/wishlist', data: {'product': slug}));

  Future<void> removeFromWishlist(String productId) =>
      _guard(() => _client.dio.delete<void>('$_p/wishlist/$productId'));

  Future<List<Address>> addresses() => _guard(() async {
    final res = await _client.dio.get<List<dynamic>>('$_p/addresses');
    return [for (final a in res.data!) Address.fromJson(a as Map<String, dynamic>)];
  });

  Future<Address> addAddress(Map<String, String> data) => _guard(() async {
    final res = await _client.dio.post<Map<String, dynamic>>('$_p/addresses', data: data);
    return Address.fromJson(res.data!);
  });

  Future<void> deleteAddress(String id) =>
      _guard(() => _client.dio.delete<void>('$_p/addresses/$id'));
}

final catalogRepositoryProvider = Provider<CatalogRepository>(
  (ref) => CatalogRepository(ref.watch(apiClientProvider)),
);
final accountRepositoryProvider = Provider<AccountRepository>(
  (ref) => AccountRepository(ref.watch(apiClientProvider)),
);

final categoriesProvider = FutureProvider<List<Category>>(
  (ref) => ref.watch(catalogRepositoryProvider).categories(),
);
final homeSectionsProvider = FutureProvider<List<PageSection>?>(
  (ref) => ref.watch(catalogRepositoryProvider).homeSections(),
);

/// Products for a query map encoded as a stable key ("k=v&k=v").
final productsProvider = FutureProvider.family<List<ProductCard>, String>(
  (ref, key) => ref.watch(catalogRepositoryProvider).products(Uri.splitQueryString(key)),
);
final productProvider = FutureProvider.family<ProductDetail, String>(
  (ref, slug) => ref.watch(catalogRepositoryProvider).product(slug),
);
final wishlistProvider = FutureProvider<List<ProductCard>>(
  (ref) => ref.watch(accountRepositoryProvider).wishlist(),
);
final addressesProvider = FutureProvider<List<Address>>(
  (ref) => ref.watch(accountRepositoryProvider).addresses(),
);

/// Stable family key for a product query.
String queryKey(Map<String, String> query) =>
    (query.entries.toList()..sort((a, b) => a.key.compareTo(b.key)))
        .map((e) => '${Uri.encodeQueryComponent(e.key)}=${Uri.encodeQueryComponent(e.value)}')
        .join('&');

/// Indian-style price label (₹1,200.00); other currencies use their code.
String formatPrice(String? amount, String currency) {
  if (amount == null || amount.isEmpty) return '';
  final n = double.tryParse(amount);
  if (n == null) return amount;
  final fixed = n.toStringAsFixed(2);
  final parts = fixed.split('.');
  final digits = parts[0];
  String grouped;
  if (digits.length <= 3) {
    grouped = digits;
  } else {
    final last3 = digits.substring(digits.length - 3);
    var rest = digits.substring(0, digits.length - 3);
    final groups = <String>[];
    while (rest.length > 2) {
      groups.insert(0, rest.substring(rest.length - 2));
      rest = rest.substring(0, rest.length - 2);
    }
    if (rest.isNotEmpty) groups.insert(0, rest);
    grouped = '${groups.join(',')},$last3';
  }
  final symbol = currency == 'INR' ? '₹' : '$currency ';
  return '$symbol$grouped.${parts[1]}';
}
