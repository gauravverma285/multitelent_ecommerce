import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

String _money(WidgetRef ref, String amount) =>
    formatPrice(amount, ref.watch(storeBootstrapProvider).value?.currency ?? 'INR');

Widget _loading<T>(AsyncValue<T> v, Widget Function(T) data) => v.when(
  data: data,
  loading: () => const Center(child: CircularProgressIndicator()),
  error: (e, _) => Center(
    child: Padding(padding: const EdgeInsets.all(24), child: Text('Could not load: $e')),
  ),
);

class CartScreen extends ConsumerWidget {
  const CartScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text('Cart')),
      body: _loading(ref.watch(cartProvider), (cart) {
        if (cart.lines.isEmpty) return const Center(child: Text('Your cart is empty.'));
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            for (final l in cart.lines)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(l.productName),
                subtitle: Text(
                  [
                    if (l.variantLabel.isNotEmpty) l.variantLabel,
                    if (l.status != 'ok') 'Unavailable',
                  ].join(' · '),
                ),
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      tooltip: 'Remove one',
                      icon: const Icon(Icons.remove),
                      onPressed: () async {
                        await ref.read(orderRepositoryProvider).setQuantity(l.id, l.quantity - 1);
                        ref.invalidate(cartProvider);
                      },
                    ),
                    Text('${l.quantity}', key: Key('qty-${l.productName}')),
                    IconButton(
                      tooltip: 'Add one',
                      icon: const Icon(Icons.add),
                      onPressed: () async {
                        await ref.read(orderRepositoryProvider).setQuantity(l.id, l.quantity + 1);
                        ref.invalidate(cartProvider);
                      },
                    ),
                  ],
                ),
              ),
            const Divider(),
            _row('Subtotal', _money(ref, cart.subtotal)),
            if ((double.tryParse(cart.discount) ?? 0) > 0)
              _row(
                cart.couponCode.isNotEmpty ? 'Discount (${cart.couponCode})' : cart.couponName,
                '−${_money(ref, cart.discount)}',
                key: const Key('cart-discount'),
              ),
            if ((double.tryParse(cart.shippingDiscount) ?? 0) > 0)
              _row('Free shipping', '−${_money(ref, cart.shippingDiscount)}'),
            _row(
              'Shipping',
              double.tryParse(cart.shipping) == 0 ? 'Free' : _money(ref, cart.shipping),
            ),
            _row('Total', _money(ref, cart.total), bold: true),
            const SizedBox(height: 12),
            CouponField(cart: cart),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: cart.hasProblems ? null : () => context.push('/checkout'),
              child: const Text('Checkout'),
            ),
          ],
        );
      }),
    );
  }
}

Widget _row(String label, String value, {bool bold = false, Key? key}) => Padding(
  key: key,
  padding: const EdgeInsets.symmetric(vertical: 4),
  child: Row(
    mainAxisAlignment: MainAxisAlignment.spaceBetween,
    children: [
      Text(label, style: TextStyle(fontWeight: bold ? FontWeight.bold : null)),
      Text(value, style: TextStyle(fontWeight: bold ? FontWeight.bold : null)),
    ],
  ),
);

class CheckoutScreen extends ConsumerStatefulWidget {
  const CheckoutScreen({super.key});

  @override
  ConsumerState<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends ConsumerState<CheckoutScreen> {
  String? _addressId;
  bool _busy = false;
  String? _error;

  Future<void> _place() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final number = await ref.read(orderRepositoryProvider).checkoutCod(addressId: _addressId);
      ref.invalidate(cartProvider);
      ref.invalidate(ordersProvider);
      if (mounted) context.go('/orders/$number');
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cart = ref.watch(cartProvider).value;
    return Scaffold(
      appBar: AppBar(title: const Text('Checkout')),
      body: _loading(ref.watch(addressesProvider), (addresses) {
        if (addresses.isEmpty) {
          return Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Add a delivery address first.'),
                const SizedBox(height: 12),
                FilledButton(
                  onPressed: () => context.push('/account/addresses'),
                  child: const Text('Add address'),
                ),
              ],
            ),
          );
        }
        _addressId ??= (addresses.where((a) => a.isDefault).firstOrNull ?? addresses.first).id;
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text('Deliver to', style: Theme.of(context).textTheme.titleMedium),
            RadioGroup<String>(
              groupValue: _addressId,
              onChanged: (v) => setState(() => _addressId = v),
              child: Column(
                children: [
                  for (final a in addresses)
                    RadioListTile<String>(
                      value: a.id,
                      title: Text(a.fullName),
                      subtitle: Text('${a.line1}, ${a.city}, ${a.state} ${a.postalCode}'),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 8),
            const ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Icon(Icons.payments_outlined),
              title: Text('Cash on delivery'),
              subtitle: Text('Online payment is available on the website.'),
            ),
            if (cart != null) _row('Total', _money(ref, cart.total), bold: true),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(_error!, style: const TextStyle(color: Colors.red)),
              ),
            const SizedBox(height: 16),
            FilledButton(
              key: const Key('place-order'),
              onPressed: _busy ? null : _place,
              child: Text(_busy ? 'Placing order…' : 'Place order'),
            ),
          ],
        );
      }),
    );
  }
}

class OrdersScreen extends ConsumerWidget {
  const OrdersScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: const Text('Orders')),
      body: _loading(
        ref.watch(ordersProvider),
        (orders) => orders.isEmpty
            ? const Center(child: Text('No orders yet.'))
            : ListView(
                children: [
                  for (final o in orders)
                    ListTile(
                      title: Text(o.number),
                      subtitle: Text(o.statusLabel),
                      trailing: Text(_money(ref, o.total)),
                      onTap: () => context.push('/orders/${o.number}'),
                    ),
                ],
              ),
      ),
    );
  }
}

class OrderScreen extends ConsumerWidget {
  const OrderScreen({super.key, required this.number});

  final String number;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(title: Text('Order $number')),
      body: _loading(
        ref.watch(orderProvider(number)),
        (o) => ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(
              o.statusLabel,
              key: const Key('order-status'),
              style: Theme.of(context).textTheme.titleLarge,
            ),
            Text('Payment: ${o.paymentStatusLabel}'),
            const SizedBox(height: 12),
            for (final (label, total) in o.lines) _row(label, _money(ref, total)),
            _row('Total', _money(ref, o.total), bold: true),
            const SizedBox(height: 16),
            Text('Tracking', style: Theme.of(context).textTheme.titleMedium),
            for (final (at, message) in o.events)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.circle, size: 10),
                title: Text(message),
                subtitle: Text(at.toLocal().toString().substring(0, 16)),
              ),
            if (o.canCancel)
              OutlinedButton(
                onPressed: () async {
                  await ref.read(orderRepositoryProvider).cancel(number);
                  ref.invalidate(orderProvider(number));
                  ref.invalidate(ordersProvider);
                },
                child: const Text('Cancel order'),
              ),
          ],
        ),
      ),
    );
  }
}

/// Discount code entry. The discount itself always comes from the server's cart.
class CouponField extends ConsumerStatefulWidget {
  const CouponField({super.key, required this.cart});

  final Cart cart;

  @override
  ConsumerState<CouponField> createState() => _CouponFieldState();
}

class _CouponFieldState extends ConsumerState<CouponField> {
  final _code = TextEditingController();
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<Cart> Function(OrderRepository repo) call) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await call(ref.read(orderRepositoryProvider));
      _code.clear();
      ref.invalidate(cartProvider);
    } on ApiException catch (e) {
      setState(() => _error = e.fields['code']?.join(' ') ?? e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cart = widget.cart;
    if (cart.couponCode.isNotEmpty) {
      return Row(
        children: [
          Expanded(
            child: Text(
              'Code ${cart.couponCode} applied'
              '${cart.couponProblem.isNotEmpty ? ': ${cart.couponProblem}' : ''}',
            ),
          ),
          TextButton(
            key: const Key('coupon-remove'),
            onPressed: _busy ? null : () => _run((r) => r.removeCoupon()),
            child: const Text('Remove'),
          ),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (cart.couponAutomatic)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text('Offer applied: ${cart.couponName}'),
          ),
        Row(
          children: [
            Expanded(
              child: TextField(
                key: const Key('coupon-code'),
                controller: _code,
                textCapitalization: TextCapitalization.characters,
                decoration: InputDecoration(labelText: 'Discount code', errorText: _error),
              ),
            ),
            const SizedBox(width: 8),
            OutlinedButton(
              key: const Key('coupon-apply'),
              onPressed: _busy
                  ? null
                  : () {
                      final code = _code.text.trim();
                      if (code.isNotEmpty) _run((r) => r.applyCoupon(code));
                    },
              child: const Text('Apply'),
            ),
          ],
        ),
      ],
    );
  }
}
