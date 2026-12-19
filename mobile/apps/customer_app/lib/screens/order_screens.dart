import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../payment.dart';
import 'catalog_widgets.dart';
import 'growth_screens.dart';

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
        if (cart.lines.isEmpty) {
          return ListView(
            padding: const EdgeInsets.all(16),
            children: const [
              SizedBox(height: 48),
              Center(child: Text('Your cart is empty.')),
              RecentlyViewedStrip(),
            ],
          );
        }
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            for (final l in cart.lines)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(l.productName),
                subtitle: Text(
                  [
                    [
                      if (l.variantLabel.isNotEmpty) l.variantLabel,
                      if (l.status != 'ok') 'Unavailable',
                    ].join(' · '),
                    for (final (label, value) in l.customization) '$label: $value',
                  ].where((t) => t.isNotEmpty).join('\n'),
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
            ..._discountRows(ref, cart),
            _row(
              'Shipping',
              double.tryParse(cart.shipping) == 0 ? 'Free' : _money(ref, cart.shipping),
            ),
            _row('Total', _money(ref, cart.total), bold: true),
            const SizedBox(height: 12),
            CouponField(cart: cart),
            PointsChoice(cart: cart),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: cart.hasProblems ? null : () => context.push('/checkout'),
              child: const Text('Checkout'),
            ),
            const RecentlyViewedStrip(),
          ],
        );
      }),
    );
  }
}

/// Coupon, points and free-shipping rows (amounts from the server).
List<Widget> _discountRows(WidgetRef ref, Cart cart) => [
  if ((double.tryParse(cart.couponDiscount) ?? 0) > 0)
    _row(
      cart.couponCode.isNotEmpty
          ? 'Discount (${cart.couponCode})'
          : (cart.couponName.isNotEmpty ? cart.couponName : 'Discount'),
      '−${_money(ref, cart.couponDiscount)}',
      key: const Key('cart-discount'),
    ),
  if ((double.tryParse(cart.pointsDiscount) ?? 0) > 0)
    _row('Points', '−${_money(ref, cart.pointsDiscount)}', key: const Key('points-discount')),
  if ((double.tryParse(cart.shippingDiscount) ?? 0) > 0)
    _row('Free shipping', '−${_money(ref, cart.shippingDiscount)}'),
];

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

class _CheckoutScreenState extends ConsumerState<CheckoutScreen> with _PaymentChoice {
  String? _addressId;
  bool _busy = false;
  String? _error;

  Future<void> _place(String method) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    String? number;
    try {
      final result = await ref
          .read(orderRepositoryProvider)
          .checkout(method: method, addressId: _addressId);
      number = result.number;
      ref
        ..invalidate(cartProvider)
        ..invalidate(ordersProvider);
      final payment = result.payment;
      var message = '';
      if (payment != null) {
        try {
          final paid = await payOrder(ref, number, payment);
          if (paid == null) message = 'Payment cancelled. You can pay from the order page.';
        } on PaymentFailed catch (e) {
          message = '${e.message} You can try again from the order page.';
        } on ApiException catch (e) {
          message = '${e.message} You can try again from the order page.';
        }
      }
      if (!mounted) return;
      if (message.isNotEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
      }
      context.go('/orders/$number');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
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
        final options = ref.watch(checkoutOptionsProvider).value;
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
            if (cart != null) ...[
              PointsChoice(cart: cart),
              if (options?.giftCards ?? false) ...[
                Text('Gift cards', style: Theme.of(context).textTheme.titleMedium),
                GiftCardsBox(cart: cart),
                const SizedBox(height: 8),
              ],
            ],
            ..._paymentChoice(context, options, cart),
            if (cart != null) ...[
              ..._discountRows(ref, cart),
              _row('Total', _money(ref, cart.total), bold: true),
              if ((double.tryParse(cart.giftCardTotal) ?? 0) > 0) ...[
                _row('Gift cards', '−${_money(ref, cart.giftCardTotal)}'),
                _row(
                  'To pay',
                  _money(ref, cart.amountDue),
                  bold: true,
                  key: const Key('amount-due'),
                ),
              ],
            ],
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(_error!, style: const TextStyle(color: Colors.red)),
              ),
            const SizedBox(height: 16),
            FilledButton(
              key: const Key('place-order'),
              onPressed: _busy || _chosen(options, cart) == null
                  ? null
                  : () => _place(_chosen(options, cart)!),
              child: Text(
                _busy
                    ? 'Placing order…'
                    : (_chosen(options, cart) == 'razorpay'
                          ? 'Pay and place order'
                          : 'Place order'),
              ),
            ),
          ],
        );
      }),
    );
  }
}

mixin _PaymentChoice on ConsumerState<CheckoutScreen> {
  String? _method;

  bool _codAllowed(CheckoutOptions o, Cart? cart) {
    if (!o.codAvailable) return false;
    final max = double.tryParse(o.codMaxAmount ?? '');
    final total = double.tryParse(cart?.amountDue ?? '');
    return max == null || total == null || total <= max;
  }

  /// The selected method, defaulting to online when available. Gift cards that cover the whole
  /// order leave nothing to choose.
  String? _chosen(CheckoutOptions? o, Cart? cart) {
    if (o == null) return null;
    if (cart?.paidByGiftCards ?? false) return 'gift_card';
    final allowed = [if (o.onlineAvailable) 'razorpay', if (_codAllowed(o, cart)) 'cod'];
    return allowed.contains(_method) ? _method : allowed.firstOrNull;
  }

  List<Widget> _paymentChoice(BuildContext context, CheckoutOptions? o, Cart? cart) {
    if (o == null) return const [LinearProgressIndicator()];
    final chosen = _chosen(o, cart);
    if (chosen == 'gift_card') {
      return const [
        ListTile(
          key: Key('paid-by-gift-card'),
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.redeem_outlined),
          title: Text('Paid in full by gift card.'),
        ),
      ];
    }
    if (chosen == null) {
      return const [
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.info_outline),
          title: Text('No payment method is available for this order.'),
        ),
      ];
    }
    return [
      Text('Payment', style: Theme.of(context).textTheme.titleMedium),
      RadioGroup<String>(
        groupValue: chosen,
        onChanged: (v) => setState(() => _method = v),
        child: Column(
          children: [
            if (o.onlineAvailable)
              RadioListTile<String>(
                key: const Key('pay-online'),
                value: 'razorpay',
                secondary: const Icon(Icons.credit_card),
                title: const Text('Pay online'),
                subtitle: Text(
                  o.simulator ? 'Test mode: no real payment' : 'UPI, cards, net banking, wallets',
                ),
              ),
            if (o.codAvailable)
              RadioListTile<String>(
                key: const Key('pay-cod'),
                value: 'cod',
                enabled: _codAllowed(o, cart),
                secondary: const Icon(Icons.payments_outlined),
                title: const Text('Cash on delivery'),
                subtitle: _codAllowed(o, cart)
                    ? null
                    : Text('Available up to ${_money(ref, o.codMaxAmount ?? '')}'),
              ),
          ],
        ),
      ),
    ];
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

  Future<void> _payNow(BuildContext context, WidgetRef ref) async {
    final messenger = ScaffoldMessenger.of(context);
    String? message;
    try {
      final params = await ref.read(orderRepositoryProvider).pay(number);
      final paid = await payOrder(ref, number, params);
      message = paid == null ? 'Payment cancelled.' : 'Payment received. Thank you!';
    } on PaymentFailed catch (e) {
      message = e.message;
    } on ApiException catch (e) {
      message = e.message;
    }
    ref.invalidate(orderProvider(number));
    messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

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
            if (o.awaitingPayment)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: _PayNowButton(onPressed: () => _payNow(context, ref)),
              ),
            const SizedBox(height: 12),
            for (final (i, (label, total)) in o.lines.indexed) ...[
              _row(label, _money(ref, total)),
              for (final (name, value) in o.lineCustomization.elementAtOrNull(i) ?? const [])
                Padding(
                  padding: const EdgeInsets.only(left: 12, bottom: 4),
                  child: Text('$name: $value', style: Theme.of(context).textTheme.bodySmall),
                ),
            ],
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

class _PayNowButton extends StatefulWidget {
  const _PayNowButton({required this.onPressed});

  final Future<void> Function() onPressed;

  @override
  State<_PayNowButton> createState() => _PayNowButtonState();
}

class _PayNowButtonState extends State<_PayNowButton> {
  bool _busy = false;

  @override
  Widget build(BuildContext context) => FilledButton.icon(
    key: const Key('pay-now'),
    icon: const Icon(Icons.lock_outline),
    onPressed: _busy
        ? null
        : () async {
            setState(() => _busy = true);
            try {
              await widget.onPressed();
            } finally {
              if (mounted) setState(() => _busy = false);
            }
          },
    label: Text(_busy ? 'Opening payment…' : 'Pay now'),
  );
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
