import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'catalog_widgets.dart';

bool comparisonOn(WidgetRef ref) =>
    ref.watch(storeBootstrapProvider).value?.hasModule(compareModule) ?? false;

/// "Compare" on product cards and the product page (when the store runs comparison).
class CompareChip extends ConsumerWidget {
  const CompareChip({super.key, required this.productId, required this.name});

  final String productId;
  final String name;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!comparisonOn(ref)) return const SizedBox.shrink();
    final chosen = ref.watch(compareIdsProvider).contains(productId);
    return FilterChip(
      key: Key('compare-$productId'),
      label: const Text('Compare'),
      tooltip: 'Compare $name',
      selected: chosen,
      visualDensity: VisualDensity.compact,
      onSelected: (_) {
        final ok = ref.read(compareIdsProvider.notifier).toggle(productId);
        final messenger = ScaffoldMessenger.of(context);
        messenger.hideCurrentSnackBar();
        if (!ok) {
          messenger.showSnackBar(
            const SnackBar(content: Text('You can compare up to $maxCompare products.')),
          );
        } else if (!chosen && ref.read(compareIdsProvider).length > 1) {
          messenger.showSnackBar(
            SnackBar(
              content: Text('${ref.read(compareIdsProvider).length} products to compare'),
              action: SnackBarAction(label: 'Compare', onPressed: () => context.push('/compare')),
            ),
          );
        }
      },
    );
  }
}

/// App bar shortcut to the comparison, shown once something is chosen.
Widget? compareAction(BuildContext context, WidgetRef ref) {
  if (!comparisonOn(ref)) return null;
  final n = ref.watch(compareIdsProvider).length;
  if (n == 0) return null;
  return IconButton(
    key: const Key('compare-action'),
    tooltip: 'Compare ($n)',
    icon: Badge(label: Text('$n'), child: const Icon(Icons.compare_arrows)),
    onPressed: () => context.push('/compare'),
  );
}

/// The products side by side; scrolls sideways when they do not fit.
class CompareScreen extends ConsumerWidget {
  const CompareScreen({super.key});

  static const labelWidth = 120.0;
  static const columnWidth = 170.0;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final currency = ref.watch(storeBootstrapProvider).value?.currency ?? 'INR';
    final ids = ref.watch(compareIdsProvider);
    final data = ref.watch(compareDataProvider);
    return Scaffold(
      appBar: AppBar(
        title: const Text('Compare'),
        actions: [
          if (ids.isNotEmpty)
            TextButton(
              onPressed: () => ref.read(compareIdsProvider.notifier).clear(),
              child: const Text('Clear'),
            ),
        ],
      ),
      body: ids.isEmpty
          ? const _Message('Tap “Compare” on up to 4 products to see them side by side.')
          : data.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (e, _) => _Message(e is ApiException ? e.message : 'Could not load.'),
              data: (d) {
                if (d.products.isEmpty) {
                  return const _Message('These products are no longer available.');
                }
                final rows = compareRows(d, (a) => formatPrice(a, currency));
                return SingleChildScrollView(
                  child: SingleChildScrollView(
                    key: const Key('compare-scroll'),
                    scrollDirection: Axis.horizontal,
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _Header(products: d.products),
                        for (final r in rows) _RowView(row: r),
                        if (d.products.length < ids.length)
                          const Padding(
                            padding: EdgeInsets.only(top: 12),
                            child: Text('Products no longer available are not shown.'),
                          ),
                      ],
                    ),
                  ),
                );
              },
            ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Text(text, textAlign: TextAlign.center),
    ),
  );
}

class _Header extends ConsumerWidget {
  const _Header({required this.products});

  final List<CompareProduct> products;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const SizedBox(width: CompareScreen.labelWidth),
      for (final p in products)
        SizedBox(
          width: CompareScreen.columnWidth,
          child: Padding(
            padding: const EdgeInsets.all(6),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                AspectRatio(
                  aspectRatio: 1,
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: p.imageUrl == null
                        ? ColoredBox(color: Colors.grey.shade200)
                        : Image.network(
                            absoluteMediaUrl(ref, p.imageUrl!),
                            fit: BoxFit.cover,
                            errorBuilder: (_, _, _) => ColoredBox(color: Colors.grey.shade200),
                          ),
                  ),
                ),
                const SizedBox(height: 6),
                InkWell(
                  onTap: () => context.push('/p/${p.slug}'),
                  child: Text(
                    p.name,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                ),
                if (p.brand.isNotEmpty) Text(p.brand, style: Theme.of(context).textTheme.bodySmall),
                const SizedBox(height: 6),
                _AddButton(product: p),
                TextButton(
                  key: Key('remove-${p.id}'),
                  onPressed: () => ref.read(compareIdsProvider.notifier).toggle(p.id),
                  child: const Text('Remove'),
                ),
              ],
            ),
          ),
        ),
    ],
  );
}

class _AddButton extends ConsumerStatefulWidget {
  const _AddButton({required this.product});

  final CompareProduct product;

  @override
  ConsumerState<_AddButton> createState() => _AddButtonState();
}

class _AddButtonState extends ConsumerState<_AddButton> {
  bool _busy = false;

  @override
  Widget build(BuildContext context) {
    final p = widget.product;
    if (p.variantId == null) {
      return OutlinedButton(
        onPressed: () => context.push('/p/${p.slug}'),
        child: const Text('Choose options'),
      );
    }
    final out = p.availability == 'out_of_stock';
    return FilledButton(
      onPressed: out || _busy
          ? null
          : () async {
              if (ref.read(sessionProvider).value == null) {
                context.push('/login?next=/compare');
                return;
              }
              setState(() => _busy = true);
              final messenger = ScaffoldMessenger.of(context);
              try {
                await ref.read(orderRepositoryProvider).add(p.variantId!);
                ref.invalidate(cartProvider);
                messenger.showSnackBar(const SnackBar(content: Text('Added to cart')));
              } on ApiException catch (e) {
                messenger.showSnackBar(SnackBar(content: Text(e.message)));
              } finally {
                if (mounted) setState(() => _busy = false);
              }
            },
      child: Text(out ? 'Out of stock' : 'Add to cart'),
    );
  }
}

class _RowView extends StatelessWidget {
  const _RowView({required this.row});

  final CompareRow row;

  @override
  Widget build(BuildContext context) {
    final highlight = row.differs ? Colors.amber.shade50 : null;
    return Container(
      key: Key('row-${row.key}'),
      decoration: BoxDecoration(
        color: highlight,
        border: Border(top: BorderSide(color: Colors.grey.shade300)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: CompareScreen.labelWidth,
            child: Padding(
              padding: const EdgeInsets.all(8),
              child: Semantics(
                label: row.differs ? '${row.label}, differs' : row.label,
                excludeSemantics: true,
                child: Text(row.label, style: const TextStyle(fontWeight: FontWeight.w600)),
              ),
            ),
          ),
          for (final c in row.cells)
            SizedBox(
              width: CompareScreen.columnWidth,
              child: Padding(padding: const EdgeInsets.all(8), child: Text(c)),
            ),
        ],
      ),
    );
  }
}
