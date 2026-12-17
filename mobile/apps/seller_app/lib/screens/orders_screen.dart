import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher.dart';

import '../seller_api.dart';
import 'common.dart';
import 'couriers_screen.dart';

/// Opens a courier label (a PDF on the courier's site) outside the app, to print or share.
final openLabelProvider = Provider<Future<bool> Function(String url)>(
  (ref) =>
      (url) => launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication),
);

final orderFilterProvider = NotifierProvider<OrderFilter, String?>(OrderFilter.new);

class OrderFilter extends Notifier<String?> {
  @override
  String? build() => 'pending';

  void set(String? value) => state = value;
}

final sellerOrdersProvider = FutureProvider.autoDispose<List<SellerOrder>>(
  (ref) => ref.watch(sellerApiProvider).orders(status: ref.watch(orderFilterProvider)),
);

const _filters = {
  'pending': 'New',
  'accepted': 'Accepted',
  'packed': 'Packed',
  'dispatched': 'Dispatched',
  'delivered': 'Delivered',
  null: 'All',
};

class OrdersScreen extends ConsumerWidget {
  const OrdersScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final filter = ref.watch(orderFilterProvider);
    final orders = ref.watch(sellerOrdersProvider);
    return Column(
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          child: Row(
            children: [
              for (final e in _filters.entries)
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    label: Text(e.value),
                    selected: filter == e.key,
                    onSelected: (_) => ref.read(orderFilterProvider.notifier).set(e.key),
                  ),
                ),
            ],
          ),
        ),
        Expanded(
          child: orders.when(
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (e, _) =>
                ErrorView(error: e, onRetry: () => ref.invalidate(sellerOrdersProvider)),
            data: (items) => items.isEmpty
                ? const Center(child: Text('No orders here.'))
                : RefreshIndicator(
                    onRefresh: () async => ref.invalidate(sellerOrdersProvider),
                    child: ListView.separated(
                      itemCount: items.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (context, i) {
                        final o = items[i];
                        final units = o.lines.fold<int>(0, (n, l) => n + (l['quantity'] as int));
                        return ListTile(
                          title: Text(o.number),
                          subtitle: Text(
                            '$units item${units == 1 ? '' : 's'} · ${label(o.status)} · '
                            '${o.paymentMethod == 'cod' ? 'COD' : 'Prepaid'}',
                          ),
                          trailing: Text(rupees(o.earning)),
                          onTap: () async {
                            await Navigator.of(context).push<void>(
                              MaterialPageRoute(builder: (_) => OrderDetailScreen(id: o.id)),
                            );
                            ref.invalidate(sellerOrdersProvider);
                          },
                        );
                      },
                    ),
                  ),
          ),
        ),
      ],
    );
  }
}

class OrderDetailScreen extends ConsumerStatefulWidget {
  const OrderDetailScreen({super.key, required this.id});

  final String id;

  @override
  ConsumerState<OrderDetailScreen> createState() => _OrderDetailScreenState();
}

class _OrderDetailScreenState extends ConsumerState<OrderDetailScreen> {
  SellerOrder? _order;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final o = await ref.read(sellerApiProvider).order(widget.id);
      if (mounted) setState(() => _order = o);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _act(String action, [Map<String, dynamic>? body]) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final o = await ref.read(sellerApiProvider).act(widget.id, action, body);
      if (mounted) setState(() => _order = o);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _reject() async {
    final reason = await _ask(context, 'Why can’t you fulfil this order?', 'Out of stock');
    if (reason != null) await _act('reject', {'reason': reason});
  }

  /// With a courier account to book with, offer it first; entering tracking by hand stays.
  Future<void> _dispatch() async {
    List<CourierOption> options = const [];
    setState(() => _busy = true);
    try {
      options = await ref.read(sellerApiProvider).courierOptions();
    } catch (_) {
      // Couriers off or unreachable: dispatch by hand as before.
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (!mounted) return;
    if (options.isNotEmpty) {
      final how = await showModalBottomSheet<String>(
        context: context,
        showDragHandle: true,
        builder: (sheet) => SafeArea(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              ListTile(
                key: const Key('dispatch-courier'),
                leading: const Icon(Icons.local_shipping_outlined),
                title: const Text('Book a courier'),
                subtitle: const Text('Rates, pickup and label from your courier account'),
                onTap: () => Navigator.pop(sheet, 'courier'),
              ),
              ListTile(
                key: const Key('dispatch-manual'),
                leading: const Icon(Icons.edit_outlined),
                title: const Text('Enter tracking by hand'),
                onTap: () => Navigator.pop(sheet, 'manual'),
              ),
            ],
          ),
        ),
      );
      if (!mounted || how == null) return;
      if (how == 'courier') {
        final o = await showModalBottomSheet<SellerOrder>(
          context: context,
          isScrollControlled: true,
          builder: (_) => CourierBookSheet(order: _order!, options: options),
        );
        if (o != null && mounted) setState(() => _order = o);
        return;
      }
    }
    final result = await showModalBottomSheet<Map<String, String>>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _DispatchSheet(),
    );
    if (result != null) await _act('dispatch', result);
  }

  Future<void> _cancelBooking() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Cancel the courier booking?'),
        content: const Text('The order goes back to packed, and you can book again.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Keep')),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Cancel booking'),
          ),
        ],
      ),
    );
    if (ok == true) await _act('courier-cancel');
  }

  Future<void> _label() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final url = await ref.read(sellerApiProvider).courierLabel(widget.id);
      final opened = await ref.read(openLabelProvider)(url);
      if (!opened && mounted) showSnack(context, 'Could not open the label.');
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final o = _order;
    final message = generalError(_error);
    return Scaffold(
      appBar: AppBar(title: Text(o?.number ?? 'Order')),
      body: o == null
          ? (_error != null
                ? ErrorView(error: _error!, onRetry: _load)
                : const Center(child: CircularProgressIndicator()))
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (message != null) ...[
                  Text(message, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                  const SizedBox(height: 12),
                ],
                Text(
                  label(o.status).toUpperCase(),
                  key: const Key('order-status'),
                  style: Theme.of(context).textTheme.labelLarge,
                ),
                const SizedBox(height: 12),
                Card(
                  child: Column(
                    children: [
                      for (final l in o.lines)
                        ListTile(
                          title: Text(
                            '${l['quantity']} × ${l['product_name']}'
                            '${(l['variant_label'] as String).isNotEmpty ? ' (${l['variant_label']})' : ''}',
                          ),
                          subtitle: Text('${l['sku']}'),
                          trailing: Text(rupees(l['line_total'] as String)),
                        ),
                      const Divider(height: 1),
                      _row('Sale', rupees(o.subtotal)),
                      _row('Store commission', '-${rupees(o.commission)}'),
                      _row('You earn', rupees(o.earning), bold: true),
                    ],
                  ),
                ),
                const SizedBox(height: 12),
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.local_shipping_outlined),
                    title: const Text('Ship to'),
                    subtitle: Text(
                      [
                            o.address['full_name'],
                            o.address['phone'],
                            o.address['line1'],
                            o.address['line2'],
                            o.address['city'],
                            o.address['state'],
                            o.address['postal_code'],
                          ].whereType<String>().where((s) => s.isNotEmpty).join(', ') +
                          (o.status == 'pending'
                              ? '\nThe full address appears once you accept.'
                              : ''),
                    ),
                  ),
                ),
                if (o.tracking != null) _trackingCard(o),
                const SizedBox(height: 16),
                if (o.status == 'pending') ...[
                  FilledButton(
                    key: const Key('order-accept'),
                    onPressed: _busy ? null : () => _act('accept'),
                    child: const Text('Accept order'),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : _reject,
                    child: const Text('Can’t fulfil'),
                  ),
                ],
                if (o.status == 'accepted')
                  FilledButton(
                    key: const Key('order-pack'),
                    onPressed: _busy ? null : () => _act('pack'),
                    child: const Text('Mark packed'),
                  ),
                if (o.status == 'accepted' || o.status == 'packed')
                  FilledButton.tonal(
                    key: const Key('order-dispatch'),
                    onPressed: _busy ? null : _dispatch,
                    child: const Text('Dispatch'),
                  ),
              ],
            ),
    );
  }

  Widget _trackingCard(SellerOrder o) {
    final t = o.tracking!;
    final status = (t['status_label'] as String?) ?? label(t['status'] as String);
    final cod = double.tryParse('${t['cod_amount'] ?? ''}') ?? 0;
    final pickup = DateTime.tryParse('${t['pickup_scheduled_for'] ?? ''}');
    return Card(
      key: const Key('order-tracking'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ListTile(
            leading: const Icon(Icons.qr_code_2),
            title: Text('${t['carrier']} ${t['number']}'),
            subtitle: Text(
              [
                'Shipment ${status.toLowerCase()}',
                if (o.isCourier)
                  cod > 0 ? 'courier collects ${rupees('${t['cod_amount']}')}' : 'prepaid',
                if (pickup != null) 'pickup ${_when(pickup)}',
              ].join(' · '),
            ),
          ),
          for (final e in o.trackingEvents.take(10))
            Padding(
              padding: const EdgeInsets.fromLTRB(72, 0, 16, 6),
              child: Text(
                [
                  if (DateTime.tryParse('${e['at'] ?? ''}') case final at?) _when(at),
                  '${e['text']}${(e['location'] as String? ?? '').isEmpty ? '' : ' (${e['location']})'}',
                ].join(' · '),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          if (o.isCourier)
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 0, 8, 8),
              child: Wrap(
                spacing: 8,
                children: [
                  if (t['status'] != 'cancelled')
                    TextButton.icon(
                      key: const Key('order-courier-label'),
                      icon: const Icon(Icons.print_outlined),
                      label: const Text('Courier label'),
                      onPressed: _busy ? null : _label,
                    ),
                  if (o.awaitingPickup)
                    TextButton(
                      key: const Key('order-courier-cancel'),
                      onPressed: _busy ? null : _cancelBooking,
                      child: const Text('Cancel booking'),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  static String _when(DateTime at) {
    final l = at.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(l.day)}/${two(l.month)} ${two(l.hour)}:${two(l.minute)}';
  }

  Widget _row(String k, String v, {bool bold = false}) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
    child: Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(k),
        Text(v, style: bold ? const TextStyle(fontWeight: FontWeight.bold) : null),
      ],
    ),
  );
}

Future<String?> _ask(BuildContext context, String title, String initial) {
  final c = TextEditingController(text: initial);
  return showDialog<String>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(title),
      content: TextField(controller: c, autofocus: true),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(context, c.text), child: const Text('OK')),
      ],
    ),
  ).whenComplete(c.dispose);
}

class _DispatchSheet extends StatefulWidget {
  const _DispatchSheet();

  @override
  State<_DispatchSheet> createState() => _DispatchSheetState();
}

class _DispatchSheetState extends State<_DispatchSheet> {
  String _carrier = carriers.first;
  final _number = TextEditingController();

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.fromLTRB(16, 16, 16, MediaQuery.viewInsetsOf(context).bottom + 16),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Dispatch', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: _carrier,
          decoration: const InputDecoration(labelText: 'Courier'),
          items: [for (final c in carriers) DropdownMenuItem(value: c, child: Text(c))],
          onChanged: (v) => setState(() => _carrier = v ?? _carrier),
        ),
        const SizedBox(height: 12),
        TextField(
          key: const Key('dispatch-tracking'),
          controller: _number,
          decoration: const InputDecoration(labelText: 'Tracking / AWB number'),
        ),
        const SizedBox(height: 16),
        FilledButton(
          key: const Key('dispatch-confirm'),
          onPressed: () => Navigator.pop(context, {
            'carrier': _carrier == 'Other' ? '' : _carrier,
            'tracking_number': _number.text.trim(),
          }),
          child: const Text('Confirm dispatch'),
        ),
      ],
    ),
  );
}
