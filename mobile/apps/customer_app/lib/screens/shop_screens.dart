import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'catalog_widgets.dart';
import 'compare_screen.dart';

/// Shared app bar actions: search, wishlist, account.
List<Widget> shopActions(BuildContext context, WidgetRef ref) {
  final user = ref.watch(sessionProvider).value;
  final compare = compareAction(context, ref);
  return [
    ?compare,
    IconButton(
      tooltip: 'Search',
      icon: const Icon(Icons.search),
      onPressed: () => context.push('/search'),
    ),
    IconButton(
      tooltip: 'Cart',
      icon: const Icon(Icons.shopping_bag_outlined),
      onPressed: () => context.push(user == null ? '/login?next=/cart' : '/cart'),
    ),
    IconButton(
      tooltip: 'Wishlist',
      icon: const Icon(Icons.favorite_border),
      onPressed: () => context.push(user == null ? '/login?next=/wishlist' : '/wishlist'),
    ),
    IconButton(
      tooltip: user == null ? 'Sign in' : 'My account',
      icon: const Icon(Icons.person_outline),
      onPressed: () => context.push(user == null ? '/login' : '/account'),
    ),
  ];
}

Widget _async<T>(AsyncValue<T> value, Widget Function(T data) builder) => value.when(
  data: builder,
  loading: () => const Center(
    child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()),
  ),
  error: (e, _) => Center(
    child: Padding(padding: const EdgeInsets.all(24), child: Text('Could not load: $e')),
  ),
);

class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final store = ref.watch(storeBootstrapProvider).requireValue;
    final home = ref.watch(homeSectionsProvider);
    return Scaffold(
      appBar: AppBar(title: Text(store.branding.storeName), actions: shopActions(context, ref)),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(homeSectionsProvider);
          ref.invalidate(categoriesProvider);
        },
        child: _async(home, (sections) {
          final shown = (sections ?? const <PageSection>[])
              .where((s) => SectionWidget.supported.contains(s.type))
              .toList();
          return ListView(
            children: [
              if (shown.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    'Welcome to ${store.branding.storeName}',
                    style: Theme.of(context).textTheme.headlineSmall,
                    textAlign: TextAlign.center,
                  ),
                ),
              for (final s in shown) SectionWidget(section: s),
              Padding(
                padding: const EdgeInsets.all(16),
                child: Wrap(
                  spacing: 12,
                  children: [
                    FilledButton.tonal(
                      onPressed: () => context.push('/categories'),
                      child: const Text('Shop by category'),
                    ),
                    OutlinedButton(
                      onPressed: () => context.push('/search'),
                      child: const Text('All products'),
                    ),
                  ],
                ),
              ),
            ],
          );
        }),
      ),
    );
  }
}

class CategoriesScreen extends ConsumerWidget {
  const CategoriesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text('Categories'), actions: shopActions(context, ref)),
      body: _async(ref.watch(categoriesProvider), (cats) {
        if (cats.isEmpty) return const Center(child: Text('No categories yet.'));
        final depth = <String, int>{};
        int depthOf(Category c) => depth[c.id] ??= c.parent == null
            ? 0
            : 1 + depthOf(cats.firstWhere((x) => x.id == c.parent, orElse: () => c));
        return ListView(
          children: [
            for (final c in cats)
              ListTile(
                contentPadding: EdgeInsets.only(left: 16.0 + depthOf(c) * 20, right: 16),
                title: Text(c.name),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => context.push('/c/${c.slug}'),
              ),
          ],
        );
      }),
    );
  }
}

const _sorts = {
  'newest': 'Newest',
  'price_asc': 'Price: low to high',
  'price_desc': 'Price: high to low',
  'name': 'Name',
};

/// Category listing (``category`` set) or search (``initialQuery``).
class ProductListScreen extends ConsumerStatefulWidget {
  const ProductListScreen({super.key, this.category, this.initialQuery = ''});

  final String? category;
  final String initialQuery;

  @override
  ConsumerState<ProductListScreen> createState() => _ProductListScreenState();
}

class _ProductListScreenState extends ConsumerState<ProductListScreen> {
  late final _search = TextEditingController(text: widget.initialQuery);
  late String _query = widget.initialQuery;
  String _sort = 'newest';
  bool _inStock = false;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final params = <String, String>{
      'page_size': '24',
      'sort': _sort,
      if (widget.category != null) 'category': widget.category!,
      if (_query.isNotEmpty) 'q': _query,
      if (_inStock) 'in_stock': 'true',
    };
    final cats = ref.watch(categoriesProvider).value ?? const <Category>[];
    final title = widget.category == null
        ? 'Search'
        : cats.where((c) => c.slug == widget.category).map((c) => c.name).firstOrNull ?? 'Products';
    return Scaffold(
      appBar: AppBar(title: Text(title), actions: shopActions(context, ref)),
      body: Column(
        children: [
          if (widget.category == null)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
              child: TextField(
                controller: _search,
                textInputAction: TextInputAction.search,
                decoration: const InputDecoration(
                  labelText: 'Search products',
                  prefixIcon: Icon(Icons.search),
                ),
                onSubmitted: (v) => setState(() => _query = v.trim()),
              ),
            ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Row(
              children: [
                DropdownButton<String>(
                  value: _sort,
                  items: [
                    for (final e in _sorts.entries)
                      DropdownMenuItem(value: e.key, child: Text(e.value)),
                  ],
                  onChanged: (v) => setState(() => _sort = v ?? 'newest'),
                ),
                const Spacer(),
                FilterChip(
                  label: const Text('In stock'),
                  selected: _inStock,
                  onSelected: (v) => setState(() => _inStock = v),
                ),
              ],
            ),
          ),
          Expanded(
            child: _async(
              ref.watch(productsProvider(queryKey(params))),
              (p) => ProductGrid(products: p),
            ),
          ),
        ],
      ),
    );
  }
}

class ProductScreen extends ConsumerStatefulWidget {
  const ProductScreen({super.key, required this.slug});

  final String slug;

  @override
  ConsumerState<ProductScreen> createState() => _ProductScreenState();
}

class _ProductScreenState extends ConsumerState<ProductScreen> {
  Map<String, String>? _selection;
  String? _recorded;
  bool _busy = false;
  final _custom = <String, TextEditingController>{};
  Map<String, String> _customErrors = {};

  @override
  void dispose() {
    for (final c in _custom.values) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _field(String id) => _custom.putIfAbsent(id, TextEditingController.new);

  /// Personalisation values to send, or null (with errors shown) when something is missing.
  Map<String, String>? _customization(ProductDetail p) {
    final errors = <String, String>{};
    final values = <String, String>{};
    for (final f in p.customizationFields) {
      final value = _field(f.id).text.trim();
      final problem = f.problem(value);
      if (problem != null) errors[f.id] = problem;
      if (value.isNotEmpty) values[f.id] = value;
    }
    setState(() => _customErrors = errors);
    return errors.isEmpty ? values : null;
  }

  List<Widget> _customizationInputs(ProductDetail p) => [
    const SizedBox(height: 16),
    Text('Personalise', style: Theme.of(context).textTheme.titleSmall),
    for (final f in p.customizationFields)
      Padding(
        padding: const EdgeInsets.only(top: 8),
        child: TextField(
          key: Key('custom-${f.id}'),
          controller: _field(f.id),
          maxLength: f.maxLength,
          minLines: f.multiline ? 2 : 1,
          maxLines: f.multiline ? 4 : 1,
          keyboardType: f.multiline ? TextInputType.multiline : TextInputType.text,
          decoration: InputDecoration(
            labelText: f.isRequired ? f.label : '${f.label} (optional)',
            errorText: _customErrors[f.id],
          ),
        ),
      ),
  ];

  @override
  Widget build(BuildContext context) {
    final currency = ref.watch(storeBootstrapProvider).value?.currency ?? 'INR';
    return Scaffold(
      appBar: AppBar(actions: shopActions(context, ref)),
      body: _async(ref.watch(productProvider(widget.slug)), (p) {
        if (_recorded != p.id) {
          _recorded = p.id;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) recordProductView(ref, p.id);
          });
        }
        final sel = _selection ??= p.initialSelection();
        final variant = p.variantFor(sel) ?? p.variants.firstOrNull;
        final images = [...?variant?.imageUrls, ...p.media];
        final user = ref.watch(sessionProvider).value;
        final saved = user == null
            ? false
            : (ref.watch(wishlistProvider).value ?? const <ProductCard>[]).any((w) => w.id == p.id);
        final availability = variant?.availability ?? p.availability;
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            AspectRatio(
              aspectRatio: 1,
              child: images.isEmpty
                  ? ColoredBox(color: Colors.grey.shade200)
                  : PageView(
                      children: [
                        for (final url in images)
                          Image.network(
                            absoluteMediaUrl(ref, url),
                            fit: BoxFit.cover,
                            errorBuilder: (_, _, _) => ColoredBox(color: Colors.grey.shade200),
                          ),
                      ],
                    ),
            ),
            const SizedBox(height: 16),
            if (p.brand.isNotEmpty)
              Text(p.brand.toUpperCase(), style: Theme.of(context).textTheme.labelMedium),
            Text(p.name, style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: 8),
            Row(
              children: [
                Text(
                  formatPrice(variant?.price, currency),
                  key: const Key('price'),
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                if (variant?.compareAtPrice != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    formatPrice(variant!.compareAtPrice, currency),
                    style: const TextStyle(
                      decoration: TextDecoration.lineThrough,
                      color: Colors.grey,
                    ),
                  ),
                ],
              ],
            ),
            for (final attr in p.variantAttributes) ...[
              const SizedBox(height: 16),
              Text(attr.name, style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                children: [
                  for (final o in attr.options)
                    ChoiceChip(
                      label: Text(o.label),
                      selected: sel[attr.code] == o.value,
                      onSelected: p.variantFor({...sel, attr.code: o.value}) == null
                          ? null
                          : (_) => setState(() => _selection = {...sel, attr.code: o.value}),
                    ),
                ],
              ),
            ],
            if (p.customizationFields.isNotEmpty) ..._customizationInputs(p),
            const SizedBox(height: 12),
            Text(
              availability.label,
              key: const Key('availability'),
              style: TextStyle(
                color: availability == Availability.outOfStock ? Colors.red : Colors.green.shade700,
              ),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: FilledButton(
                    key: const Key('add-to-cart'),
                    onPressed: variant == null || availability == Availability.outOfStock || _busy
                        ? null
                        : () async {
                            if (user == null) {
                              context.push('/login?next=/p/${p.slug}');
                              return;
                            }
                            final customization = _customization(p);
                            if (customization == null) return;
                            setState(() => _busy = true);
                            try {
                              await ref
                                  .read(orderRepositoryProvider)
                                  .add(variant.id, customization: customization);
                              for (final c in _custom.values) {
                                c.clear();
                              }
                              ref.invalidate(cartProvider);
                              if (context.mounted) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  SnackBar(
                                    content: const Text('Added to cart'),
                                    action: SnackBarAction(
                                      label: 'View cart',
                                      onPressed: () => context.push('/cart'),
                                    ),
                                  ),
                                );
                              }
                            } on ApiException catch (e) {
                              const prefix = 'customization.';
                              setState(
                                () => _customErrors = {
                                  for (final MapEntry(:key, :value) in e.fields.entries)
                                    if (key.startsWith(prefix))
                                      key.substring(prefix.length): value.join(' '),
                                },
                              );
                              if (context.mounted) {
                                ScaffoldMessenger.of(context)
                                    .showSnackBar(SnackBar(content: Text(e.message)));
                              }
                            } finally {
                              if (mounted) setState(() => _busy = false);
                            }
                          },
                    child: Text(
                      availability == Availability.outOfStock ? 'Sold out' : 'Add to cart',
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                IconButton.outlined(
                  tooltip: saved ? 'Remove from wishlist' : 'Save to wishlist',
                  icon: Icon(saved ? Icons.favorite : Icons.favorite_border),
                  onPressed: _busy
                      ? null
                      : () async {
                          if (user == null) {
                            context.push('/login?next=/p/${p.slug}');
                            return;
                          }
                          setState(() => _busy = true);
                          final repo = ref.read(accountRepositoryProvider);
                          try {
                            saved
                                ? await repo.removeFromWishlist(p.id)
                                : await repo.addToWishlist(p.slug);
                            ref.invalidate(wishlistProvider);
                          } finally {
                            if (mounted) setState(() => _busy = false);
                          }
                        },
                ),
              ],
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: CompareChip(productId: p.id, name: p.name),
            ),
            if (p.description.isNotEmpty) ...[
              const SizedBox(height: 24),
              Text('Description', style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 6),
              Text(p.description),
            ],
            if (p.specifications.isNotEmpty) ...[
              const SizedBox(height: 24),
              Text('Specifications', style: Theme.of(context).textTheme.titleMedium),
              for (final (name, value) in p.specifications)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: Text(name),
                  trailing: Text(value),
                ),
            ],
            RecentlyViewedStrip(exclude: p.id),
          ],
        );
      }),
    );
  }
}

class RecentlyViewedScreen extends ConsumerWidget {
  const RecentlyViewedScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = ref.watch(recentlyViewedProvider);
    return Scaffold(
      appBar: AppBar(
        title: const Text('Recently viewed'),
        actions: [
          if (items.value?.isNotEmpty ?? false)
            TextButton(
              key: const Key('recent-clear'),
              onPressed: () async {
                try {
                  await ref
                      .read(recentlyViewedRepositoryProvider)
                      .clear(signedIn: ref.read(sessionProvider).value != null);
                } on ApiException catch (e) {
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
                  }
                }
                ref.invalidate(recentlyViewedProvider);
              },
              child: const Text('Clear'),
            ),
        ],
      ),
      body: _async(
        items,
        (list) => list.isEmpty
            ? const Center(child: Text('Products you look at will appear here.'))
            : ProductGrid(products: list),
      ),
    );
  }
}

class WishlistScreen extends ConsumerWidget {
  const WishlistScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text('Wishlist')),
      body: _async(
        ref.watch(wishlistProvider),
        (items) => items.isEmpty
            ? const Center(child: Text('Nothing saved yet.'))
            : ProductGrid(products: items),
      ),
    );
  }
}

class AddressesScreen extends ConsumerWidget {
  const AddressesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text('Addresses')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => showModalBottomSheet<void>(
          context: context,
          isScrollControlled: true,
          builder: (_) => const _AddressForm(),
        ),
        icon: const Icon(Icons.add),
        label: const Text('Add address'),
      ),
      body: _async(
        ref.watch(addressesProvider),
        (list) => list.isEmpty
            ? const Center(child: Text('No saved addresses yet.'))
            : ListView(
                children: [
                  for (final a in list)
                    ListTile(
                      title: Text(a.fullName + (a.isDefault ? '  · Default' : '')),
                      subtitle: Text(
                        '${a.line1}\n${a.city}, ${a.state} ${a.postalCode}\n${a.phone}',
                      ),
                      isThreeLine: true,
                      trailing: IconButton(
                        tooltip: 'Delete address',
                        icon: const Icon(Icons.delete_outline),
                        onPressed: () async {
                          await ref.read(accountRepositoryProvider).deleteAddress(a.id);
                          ref.invalidate(addressesProvider);
                        },
                      ),
                    ),
                ],
              ),
      ),
    );
  }
}

class _AddressForm extends ConsumerStatefulWidget {
  const _AddressForm();

  @override
  ConsumerState<_AddressForm> createState() => _AddressFormState();
}

class _AddressFormState extends ConsumerState<_AddressForm> {
  final _fields = {
    'full_name': TextEditingController(),
    'phone': TextEditingController(),
    'line1': TextEditingController(),
    'city': TextEditingController(),
    'state': TextEditingController(),
    'postal_code': TextEditingController(),
  };
  static const _labels = {
    'full_name': 'Full name',
    'phone': 'Mobile number',
    'line1': 'House / flat, street',
    'city': 'City',
    'state': 'State',
    'postal_code': 'PIN code',
  };
  Map<String, String> _errors = {};
  bool _saving = false;

  @override
  void dispose() {
    for (final c in _fields.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      await ref.read(accountRepositoryProvider).addAddress({
        for (final e in _fields.entries) e.key: e.value.text.trim(),
        'country': 'IN',
      });
      ref.invalidate(addressesProvider);
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      setState(() => _errors = {for (final f in e.fields.entries) f.key: f.value.join(' ')});
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.fromLTRB(16, 16, 16, MediaQuery.of(context).viewInsets.bottom + 16),
    child: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final e in _fields.entries)
            TextField(
              controller: e.value,
              decoration: InputDecoration(labelText: _labels[e.key], errorText: _errors[e.key]),
              keyboardType: e.key == 'phone' || e.key == 'postal_code'
                  ? TextInputType.number
                  : TextInputType.text,
            ),
          const SizedBox(height: 16),
          FilledButton(onPressed: _saving ? null : _save, child: const Text('Save address')),
        ],
      ),
    ),
  );
}
