import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../seller_api.dart';
import 'common.dart';
import 'product_form.dart';

final sellerProductsProvider = FutureProvider.autoDispose<List<SellerProduct>>(
  (ref) => ref.watch(sellerApiProvider).products(),
);
final sellerStockProvider = FutureProvider.autoDispose<List<StockRow>>(
  (ref) => ref.watch(sellerApiProvider).stock(),
);

const _approval = {
  'pending': ('In review', Colors.orange),
  'approved': ('Approved', Colors.green),
  'rejected': ('Needs changes', Colors.red),
};

class ProductsScreen extends ConsumerWidget {
  const ProductsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final products = ref.watch(sellerProductsProvider);
    final stock = ref.watch(sellerStockProvider).value ?? const [];
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('add-product'),
        onPressed: () => _open(context, ref, null),
        icon: const Icon(Icons.add),
        label: const Text('Add product'),
      ),
      body: products.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorView(error: e, onRetry: () => ref.invalidate(sellerProductsProvider)),
        data: (items) => items.isEmpty
            ? const Center(child: Text('No products yet. Add your first one.'))
            : RefreshIndicator(
                onRefresh: () async {
                  ref.invalidate(sellerProductsProvider);
                  ref.invalidate(sellerStockProvider);
                },
                child: ListView.separated(
                  padding: const EdgeInsets.only(bottom: 96),
                  itemCount: items.length,
                  separatorBuilder: (_, _) => const Divider(height: 1),
                  itemBuilder: (context, i) {
                    final p = items[i];
                    final a = _approval[p.approvalStatus] ?? (p.approvalStatus, Colors.grey);
                    final ids = {for (final v in p.variants) v.id};
                    final rows = stock.where((s) => ids.contains(s.variant)).toList();
                    final onHand = rows.fold(0, (n, s) => n + s.onHand);
                    return ListTile(
                      leading: p.media.isEmpty
                          ? const CircleAvatar(child: Icon(Icons.inventory_2_outlined))
                          : CircleAvatar(backgroundImage: NetworkImage(p.media.first.url)),
                      title: Text(p.name),
                      subtitle: Text(
                        '${p.hasVariants ? 'From ' : ''}${rupees(p.price)}'
                        '${p.hasVariants ? ' · ${p.variants.length} variants' : ''}'
                        ' · ${p.status == 'active' ? 'Live' : 'Draft'}'
                        '${rows.isNotEmpty ? ' · $onHand in stock' : ''}'
                        '${p.rejectionReason.isNotEmpty ? '\n${p.rejectionReason}' : ''}',
                      ),
                      isThreeLine: p.rejectionReason.isNotEmpty,
                      trailing: Chip(
                        label: Text(a.$1, style: TextStyle(color: a.$2)),
                        side: BorderSide(color: a.$2),
                      ),
                      onTap: () => _open(context, ref, p, rows),
                    );
                  },
                ),
              ),
      ),
    );
  }

  Future<void> _open(
    BuildContext context,
    WidgetRef ref,
    SellerProduct? p, [
    List<StockRow> rows = const [],
  ]) async {
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => ProductFormScreen(product: p, stock: rows),
      ),
    );
    if (saved == true) {
      ref.invalidate(sellerProductsProvider);
      ref.invalidate(sellerStockProvider);
    }
  }
}
