import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../seller_api.dart';
import 'common.dart';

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
                    final row = stock.where((s) => s.variant == p.variantId).firstOrNull;
                    return ListTile(
                      leading: p.media.isEmpty
                          ? const CircleAvatar(child: Icon(Icons.inventory_2_outlined))
                          : CircleAvatar(backgroundImage: NetworkImage(p.media.first.url)),
                      title: Text(p.name),
                      subtitle: Text(
                        '${rupees(p.price)} · ${p.status == 'active' ? 'Live' : 'Draft'}'
                        '${row != null ? ' · ${row.onHand} in stock' : ''}'
                        '${p.rejectionReason.isNotEmpty ? '\n${p.rejectionReason}' : ''}',
                      ),
                      isThreeLine: p.rejectionReason.isNotEmpty,
                      trailing: Chip(
                        label: Text(a.$1, style: TextStyle(color: a.$2)),
                        side: BorderSide(color: a.$2),
                      ),
                      onTap: () => _open(context, ref, p, row),
                    );
                  },
                ),
              ),
      ),
    );
  }

  Future<void> _open(BuildContext context, WidgetRef ref, SellerProduct? p, [StockRow? row]) async {
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => ProductFormScreen(product: p, stock: row),
      ),
    );
    if (saved == true) {
      ref.invalidate(sellerProductsProvider);
      ref.invalidate(sellerStockProvider);
    }
  }
}

class ProductFormScreen extends ConsumerStatefulWidget {
  const ProductFormScreen({super.key, this.product, this.stock});

  final SellerProduct? product;
  final StockRow? stock;

  @override
  ConsumerState<ProductFormScreen> createState() => _ProductFormScreenState();
}

class _ProductFormScreenState extends ConsumerState<ProductFormScreen> {
  final _form = GlobalKey<FormState>();
  late final _name = TextEditingController(text: widget.product?.name);
  late final _sku = TextEditingController(text: widget.product?.sku);
  late final _price = TextEditingController(text: widget.product?.price);
  late final _description = TextEditingController(text: widget.product?.description);
  final _stockChange = TextEditingController();
  late bool _active = widget.product == null || widget.product!.status == 'active';
  late final List<MediaRef> _media = [...?widget.product?.media];
  bool _busy = false;
  Object? _error;

  @override
  void dispose() {
    for (final c in [_name, _sku, _price, _description, _stockChange]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickImage() async {
    final file = await ImagePicker().pickImage(source: ImageSource.gallery, maxWidth: 2000);
    if (file == null) return;
    setState(() => _busy = true);
    try {
      final ref0 = await ref
          .read(sellerApiProvider)
          .uploadImage(await file.readAsBytes(), file.name);
      setState(() => _media.add(ref0));
    } catch (e) {
      setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = ref.read(sellerApiProvider);
    try {
      final saved = await api.saveProduct(
        id: widget.product?.id,
        variantId: widget.product?.variantId,
        name: _name.text.trim(),
        sku: _sku.text.trim(),
        price: _price.text.trim(),
        description: _description.text.trim(),
        active: _active,
        mediaIds: _media.map((m) => m.id).toList(),
      );
      final change = int.tryParse(_stockChange.text.trim()) ?? 0;
      if (change != 0 && saved.variantId != null) {
        await api.adjustStock(saved.variantId!, change, 'correction');
      }
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final message = generalError(_error);
    final editing = widget.product != null;
    return Scaffold(
      appBar: AppBar(title: Text(editing ? 'Edit product' : 'New product')),
      body: SafeArea(
        child: Form(
          key: _form,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (message != null) ...[
                Text(message, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                const SizedBox(height: 12),
              ],
              if (editing && widget.product!.rejectionReason.isNotEmpty)
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.feedback_outlined),
                    title: const Text('The store asked for changes'),
                    subtitle: Text(widget.product!.rejectionReason),
                  ),
                ),
              TextFormField(
                key: const Key('product-name'),
                controller: _name,
                decoration: InputDecoration(
                  labelText: 'Product name',
                  errorText: fieldError(_error, 'name'),
                ),
                validator: validateRequired,
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: TextFormField(
                      key: const Key('product-sku'),
                      controller: _sku,
                      decoration: InputDecoration(
                        labelText: 'SKU',
                        errorText: fieldError(_error, 'variants[0].sku'),
                      ),
                      validator: validateRequired,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: TextFormField(
                      key: const Key('product-price'),
                      controller: _price,
                      decoration: const InputDecoration(labelText: 'Price (₹)'),
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      validator: validatePrice,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _description,
                decoration: const InputDecoration(labelText: 'Description'),
                minLines: 3,
                maxLines: 8,
              ),
              const SizedBox(height: 12),
              Text('Photos', style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final m in _media)
                    Stack(
                      children: [
                        ClipRRect(
                          borderRadius: BorderRadius.circular(8),
                          child: Image.network(
                            m.url,
                            width: 72,
                            height: 72,
                            fit: BoxFit.cover,
                            errorBuilder: (_, _, _) =>
                                const SizedBox(width: 72, height: 72, child: Icon(Icons.image)),
                          ),
                        ),
                        Positioned(
                          right: 0,
                          top: 0,
                          child: IconButton.filledTonal(
                            visualDensity: VisualDensity.compact,
                            tooltip: 'Remove photo',
                            icon: const Icon(Icons.close, size: 14),
                            onPressed: () => setState(() => _media.remove(m)),
                          ),
                        ),
                      ],
                    ),
                  if (_media.length < 10)
                    OutlinedButton.icon(
                      onPressed: _busy ? null : _pickImage,
                      icon: const Icon(Icons.add_photo_alternate_outlined),
                      label: const Text('Add photo'),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              TextFormField(
                key: const Key('product-stock'),
                controller: _stockChange,
                decoration: InputDecoration(
                  labelText: editing ? 'Change stock by (e.g. 5 or -2)' : 'Opening stock',
                  helperText: widget.stock != null
                      ? '${widget.stock!.onHand} on hand, ${widget.stock!.reserved} reserved'
                      : null,
                ),
                keyboardType: const TextInputType.numberWithOptions(signed: true),
                validator: (v) => v == null || v.trim().isEmpty || int.tryParse(v.trim()) != null
                    ? null
                    : 'Enter a whole number.',
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('List for sale'),
                subtitle: const Text('Goes live once the store approves it.'),
                value: _active,
                onChanged: (v) => setState(() => _active = v),
              ),
              const SizedBox(height: 12),
              FilledButton(
                key: const Key('product-save'),
                onPressed: _busy ? null : _save,
                child: Text(_busy ? 'Saving…' : 'Save'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
