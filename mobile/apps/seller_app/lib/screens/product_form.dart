import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../seller_api.dart';
import 'common.dart';

final sellerCategoriesProvider = FutureProvider.autoDispose<List<CategoryOption>>(
  (ref) => ref.watch(sellerApiProvider).categories(),
);

const maxOptions = 3;

/// One option the product varies by (an attribute code) and the values chosen for it.
class _Option {
  _Option(this.code, [Iterable<String> values = const []]) : values = {...values};

  String? code;
  final Set<String> values;
}

/// Editable copy of one variant row.
class _Row {
  _Row(this.base, {this.onHand})
    : sku = TextEditingController(text: base.sku),
      price = TextEditingController(text: _plain(base.price)),
      compare = TextEditingController(text: _plain(base.compareAtPrice)),
      stock = TextEditingController(),
      active = base.isActive;

  final VariantRow base;
  final TextEditingController sku;
  final TextEditingController price;
  final TextEditingController compare;
  final TextEditingController stock;
  bool active;
  final int? onHand;

  VariantRow get value => base.copyWith(
    sku: sku.text.trim(),
    price: price.text.trim(),
    compareAtPrice: compare.text.trim(),
    isActive: active,
  );

  void dispose() {
    for (final c in [sku, price, compare, stock]) {
      c.dispose();
    }
  }
}

/// "799.00" -> "799" for editing; the server accepts either.
String _plain(String v) => v.endsWith('.00') ? v.substring(0, v.length - 3) : v;

String? _optionalPrice(String? v) => v == null || v.trim().isEmpty ? null : validatePrice(v);

String? _wholeNumber(String? v) => v == null || v.trim().isEmpty || int.tryParse(v.trim()) != null
    ? null
    : 'Enter a whole number.';

class ProductFormScreen extends ConsumerStatefulWidget {
  const ProductFormScreen({super.key, this.product, this.stock = const []});

  final SellerProduct? product;
  final List<StockRow> stock;

  @override
  ConsumerState<ProductFormScreen> createState() => _ProductFormScreenState();
}

class _ProductFormScreenState extends ConsumerState<ProductFormScreen> {
  final _form = GlobalKey<FormState>();
  late final _name = TextEditingController(text: widget.product?.name);
  late final _description = TextEditingController(text: widget.product?.description);
  late final _simple = _Row(
    widget.product?.variants.firstOrNull ?? const VariantRow(sku: '', price: ''),
    onHand: _onHand(widget.product?.variantId),
  );
  late bool _active = widget.product == null || widget.product!.status == 'active';
  late final List<MediaRef> _media = [...?widget.product?.media];
  late String? _category = widget.product?.primaryCategory;
  late final Map<String, dynamic> _attributes = {...?widget.product?.attributes};
  late bool _hasVariants = widget.product?.hasVariants ?? false;
  late final List<_Option> _options = [
    for (final code in widget.product?.variantAttributes ?? const <String>[])
      _Option(code, [
        for (final v in widget.product!.variants)
          if (v.options[code] != null) v.options[code]!,
      ]),
  ];
  late final List<_Row> _rows = [
    if (widget.product?.hasVariants ?? false)
      for (final v in widget.product!.variants) _Row(v, onHand: _onHand(v.id)),
  ];
  List<CategoryAttribute> _attrs = const [];
  bool _attrsLoading = false;
  bool _busy = false;
  Object? _error;

  int? _onHand(String? variant) =>
      widget.stock.where((s) => s.variant == variant).firstOrNull?.onHand;

  @override
  void initState() {
    super.initState();
    if (_category != null) _loadAttributes(_category!, keepOptions: true);
  }

  @override
  void dispose() {
    for (final c in [_name, _description]) {
      c.dispose();
    }
    _simple.dispose();
    for (final r in _rows) {
      r.dispose();
    }
    super.dispose();
  }

  CategoryAttribute? _attr(String? code) =>
      _attrs.where((a) => a.isVariant && a.code == code).firstOrNull;

  List<CategoryAttribute> get _variantAttrs => _attrs.where((a) => a.isVariant).toList();

  Future<void> _loadAttributes(String category, {bool keepOptions = false}) async {
    setState(() => _attrsLoading = true);
    try {
      final attrs = await ref.read(sellerApiProvider).categoryAttributes(category);
      if (!mounted || category != _category) return;
      setState(() {
        _attrs = attrs;
        final codes = {for (final a in attrs.where((a) => a.isVariant)) a.code};
        final dropped = _options.where((o) => o.code != null && !codes.contains(o.code));
        if (!keepOptions && dropped.isNotEmpty) {
          _options.removeWhere((o) => dropped.contains(o));
          _clearRows();
        }
        if (codes.isEmpty && !keepOptions) _hasVariants = false;
        for (final a in attrs.where((a) => a.isRequired && !a.isVariant)) {
          if (a.type == 'boolean') _attributes.putIfAbsent(a.code, () => false);
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _attrsLoading = false);
    }
  }

  void _clearRows() {
    for (final r in _rows) {
      r.dispose();
    }
    _rows.clear();
  }

  Map<String, List<String>> get _selection => {
    for (final o in _options)
      if (o.code != null && o.values.isNotEmpty)
        // In the store's option order (as chosen while the options are still loading).
        o.code!:
            _attr(o.code)?.options.map((opt) => opt.value).where(o.values.contains).toList() ??
            o.values.toList(),
  };

  Future<void> _generate() async {
    final selection = _selection;
    if (_category == null || selection.isEmpty) {
      setState(() => _error = 'Choose at least one option and its values first.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final rows = await ref
          .read(sellerApiProvider)
          .variantMatrix(
            name: _name.text.trim(),
            price: _simple.price.text.trim(),
            category: _category!,
            options: selection,
          );
      // Rows that already exist (same option values) keep their SKU, price and stock.
      final kept = {for (final r in _rows) r.base.optionKey: r};
      final next = [for (final v in rows) kept.remove(v.optionKey) ?? _Row(v)];
      for (final r in kept.values) {
        r.dispose();
      }
      setState(() {
        _rows
          ..clear()
          ..addAll(next);
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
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
    final selection = _selection;
    if (_hasVariants && (selection.isEmpty || _rows.isEmpty)) {
      setState(() => _error = 'Choose the options, then generate the variants.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = ref.read(sellerApiProvider);
    final rows = _hasVariants ? _rows : [_simple];
    try {
      final saved = await api.saveProduct(
        id: widget.product?.id,
        name: _name.text.trim(),
        description: _description.text.trim(),
        active: _active,
        mediaIds: _media.map((m) => m.id).toList(),
        primaryCategory: _category,
        categories: widget.product?.categories ?? const [],
        attributes: _attributes,
        variantAttributes: _hasVariants ? selection.keys.toList() : const [],
        variants: [for (final r in rows) r.value],
      );
      // Stock is per variant: match the saved rows by SKU.
      final ids = {for (final v in saved.variants) v.sku.toUpperCase(): v.id};
      for (final r in rows) {
        final change = int.tryParse(r.stock.text.trim()) ?? 0;
        final id = ids[r.sku.text.trim().toUpperCase()];
        if (change != 0 && id != null) await api.adjustStock(id, change, 'correction');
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
    final message = _error is String ? _error as String : generalError(_error);
    final editing = widget.product != null;
    final categories = ref.watch(sellerCategoriesProvider).value ?? const <CategoryOption>[];
    final required = _attrs.where((a) => a.isRequired && !a.isVariant).toList();
    return Scaffold(
      appBar: AppBar(title: Text(editing ? 'Edit product' : 'New product')),
      body: SafeArea(
        child: Form(
          key: _form,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (message != null) ...[
                Text(
                  message,
                  key: const Key('product-error'),
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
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
              DropdownButtonFormField<String>(
                key: const Key('product-category'),
                initialValue: categories.any((c) => c.id == _category) ? _category : null,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: 'Category',
                  errorText: fieldError(_error, 'primary_category'),
                ),
                items: [
                  for (final c in categories)
                    DropdownMenuItem(value: c.id, child: Text('${'  ' * c.depth}${c.name}')),
                ],
                validator: (v) =>
                    _hasVariants && v == null ? 'Choose a category for the options.' : null,
                onChanged: (v) {
                  if (v == null || v == _category) return;
                  setState(() => _category = v);
                  _loadAttributes(v);
                },
              ),
              if (_attrsLoading) const LinearProgressIndicator(),
              for (final a in required) ...[const SizedBox(height: 12), _attributeField(a)],
              const SizedBox(height: 12),
              TextFormField(
                controller: _description,
                decoration: const InputDecoration(labelText: 'Description'),
                minLines: 3,
                maxLines: 8,
              ),
              const SizedBox(height: 12),
              _photos(context),
              const SizedBox(height: 4),
              SwitchListTile(
                key: const Key('product-has-variants'),
                contentPadding: EdgeInsets.zero,
                title: const Text('This product has options'),
                subtitle: Text(
                  _variantAttrs.isEmpty
                      ? (_category == null
                            ? 'Choose a category to see its options (size, colour…).'
                            : 'This category has no options.')
                      : 'For example ${_variantAttrs.map((a) => a.name).join(', ')}.',
                ),
                value: _hasVariants,
                // A product saved with variants keeps them.
                onChanged: _variantAttrs.isEmpty || (editing && widget.product!.hasVariants)
                    ? null
                    : (v) => setState(() {
                        _hasVariants = v;
                        if (v && _options.isEmpty) _options.add(_Option(null));
                      }),
              ),
              if (_hasVariants) ..._variantEditor(context) else ..._simpleEditor(),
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

  Widget _attributeField(CategoryAttribute a) {
    final error = fieldError(_error, 'attributes.${a.code}');
    final value = _attributes[a.code];
    switch (a.type) {
      case 'text' || 'number':
        return TextFormField(
          key: Key('attr-${a.code}'),
          initialValue: value?.toString(),
          decoration: InputDecoration(labelText: a.name, errorText: error),
          keyboardType: a.type == 'number'
              ? const TextInputType.numberWithOptions(decimal: true)
              : null,
          validator: (v) => a.type == 'number' && num.tryParse(v?.trim() ?? '') == null
              ? 'Enter a number.'
              : validateRequired(v),
          onChanged: (v) =>
              _attributes[a.code] = a.type == 'number' ? num.tryParse(v.trim()) : v.trim(),
        );
      case 'dropdown':
        return DropdownButtonFormField<String>(
          key: Key('attr-${a.code}'),
          initialValue: a.options.any((o) => o.value == value) ? value as String : null,
          decoration: InputDecoration(labelText: a.name, errorText: error),
          items: [
            for (final o in a.options) DropdownMenuItem(value: o.value, child: Text(o.label)),
          ],
          validator: (v) => v == null ? 'Choose one.' : null,
          onChanged: (v) => setState(() => _attributes[a.code] = v),
        );
      case 'boolean':
        return SwitchListTile(
          key: Key('attr-${a.code}'),
          contentPadding: EdgeInsets.zero,
          title: Text(a.name),
          value: value == true,
          onChanged: (v) => setState(() => _attributes[a.code] = v),
        );
      default:
        return ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.info_outline),
          title: Text('${a.name} is required in this category'),
          subtitle: Text(error ?? 'Ask the store to fill it in for you.'),
        );
    }
  }

  Widget _photos(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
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
    ],
  );

  List<Widget> _simpleEditor() => [
    Row(
      children: [
        Expanded(
          child: TextFormField(
            key: const Key('product-sku'),
            controller: _simple.sku,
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
            controller: _simple.price,
            decoration: InputDecoration(
              labelText: 'Price (₹)',
              errorText: fieldError(_error, 'variants[0].price'),
            ),
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            validator: validatePrice,
          ),
        ),
      ],
    ),
    const SizedBox(height: 12),
    TextFormField(
      key: const Key('product-compare'),
      controller: _simple.compare,
      decoration: InputDecoration(
        labelText: 'Compare-at price (₹, optional)',
        errorText: fieldError(_error, 'variants[0].compare_at_price'),
      ),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      validator: _optionalPrice,
    ),
    const SizedBox(height: 12),
    TextFormField(
      key: const Key('product-stock'),
      controller: _simple.stock,
      decoration: InputDecoration(
        labelText: widget.product != null ? 'Change stock by (e.g. 5 or -2)' : 'Opening stock',
        helperText: _stockHelp(widget.product?.variantId),
      ),
      keyboardType: const TextInputType.numberWithOptions(signed: true),
      validator: _wholeNumber,
    ),
  ];

  String? _stockHelp(String? variant) {
    final row = widget.stock.where((s) => s.variant == variant).firstOrNull;
    return row == null ? null : '${row.onHand} on hand, ${row.reserved} reserved';
  }

  List<Widget> _variantEditor(BuildContext context) {
    final attrs = _variantAttrs;
    final used = {for (final o in _options) o.code};
    return [
      Text('Options', style: Theme.of(context).textTheme.titleSmall),
      TextFormField(
        key: const Key('variants-price'),
        controller: _simple.price,
        decoration: const InputDecoration(
          labelText: 'Price for new variants (₹)',
          helperText: 'Each variant can have its own price below.',
        ),
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        validator: _optionalPrice,
      ),
      for (final (i, o) in _options.indexed)
        Card(
          margin: const EdgeInsets.symmetric(vertical: 6),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        key: Key('option-$i'),
                        initialValue: attrs.any((a) => a.code == o.code) ? o.code : null,
                        decoration: InputDecoration(
                          labelText: 'Option ${i + 1}',
                          errorText: o.code == null
                              ? null
                              : fieldError(_error, 'options.${o.code}'),
                        ),
                        items: [
                          for (final a in attrs)
                            if (a.code == o.code || !used.contains(a.code))
                              DropdownMenuItem(value: a.code, child: Text(a.name)),
                        ],
                        onChanged: (v) => setState(() {
                          o.code = v;
                          o.values.clear();
                        }),
                      ),
                    ),
                    IconButton(
                      tooltip: 'Remove option',
                      icon: const Icon(Icons.delete_outline),
                      onPressed: () => setState(() => _options.removeAt(i)),
                    ),
                  ],
                ),
                if (_attr(o.code) case final attr?)
                  Wrap(
                    spacing: 6,
                    children: [
                      for (final v in attr.options)
                        FilterChip(
                          key: Key('value-${o.code}-${v.value}'),
                          label: Text(v.label),
                          selected: o.values.contains(v.value),
                          onSelected: (on) =>
                              setState(() => on ? o.values.add(v.value) : o.values.remove(v.value)),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ),
      Row(
        children: [
          if (_options.length < maxOptions && _options.length < attrs.length)
            TextButton.icon(
              key: const Key('add-option'),
              onPressed: () => setState(() => _options.add(_Option(null))),
              icon: const Icon(Icons.add),
              label: const Text('Add option'),
            ),
          const Spacer(),
          FilledButton.tonal(
            key: const Key('generate-variants'),
            onPressed: _busy ? null : _generate,
            child: Text(_rows.isEmpty ? 'Generate variants' : 'Update variants'),
          ),
        ],
      ),
      if (_rows.isEmpty)
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 8),
          child: Text('Choose option values, then generate one row per combination.'),
        ),
      for (final (i, r) in _rows.indexed) _variantCard(i, r),
      if (fieldError(_error, 'variants') case final e?)
        Text(e, style: TextStyle(color: Theme.of(context).colorScheme.error)),
    ];
  }

  Widget _variantCard(int i, _Row r) {
    final attrs = {for (final a in _variantAttrs) a.code: a};
    final title = r.base.options.entries
        .map((e) => attrs[e.key]?.labelOf(e.value) ?? e.value)
        .join(' / ');
    String? err(String f) => fieldError(_error, 'variants[$i].$f');
    return Card(
      key: Key('variant-$i'),
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
        child: Column(
          children: [
            SwitchListTile(
              key: Key('variant-active-$i'),
              contentPadding: EdgeInsets.zero,
              title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
              subtitle: Text(
                [
                  r.active ? 'On sale' : 'Off',
                  if (r.onHand != null) '${r.onHand} in stock',
                ].join(' · '),
              ),
              value: r.active,
              onChanged: (v) => setState(() => r.active = v),
            ),
            Row(
              children: [
                Expanded(
                  child: TextFormField(
                    key: Key('variant-sku-$i'),
                    controller: r.sku,
                    decoration: InputDecoration(labelText: 'SKU', errorText: err('sku')),
                    validator: validateRequired,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextFormField(
                    key: Key('variant-price-$i'),
                    controller: r.price,
                    decoration: InputDecoration(labelText: 'Price (₹)', errorText: err('price')),
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    validator: validatePrice,
                  ),
                ),
              ],
            ),
            Row(
              children: [
                Expanded(
                  child: TextFormField(
                    key: Key('variant-compare-$i'),
                    controller: r.compare,
                    decoration: InputDecoration(
                      labelText: 'Compare-at (₹)',
                      errorText: err('compare_at_price'),
                    ),
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    validator: _optionalPrice,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextFormField(
                    key: Key('variant-stock-$i'),
                    controller: r.stock,
                    decoration: InputDecoration(
                      labelText: r.base.id == null ? 'Opening stock' : 'Change stock by',
                    ),
                    keyboardType: const TextInputType.numberWithOptions(signed: true),
                    validator: _wholeNumber,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
