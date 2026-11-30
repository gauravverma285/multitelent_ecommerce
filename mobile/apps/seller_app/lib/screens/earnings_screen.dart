import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../seller_api.dart';
import 'common.dart';

final dashboardProvider = FutureProvider.autoDispose<Dashboard>(
  (ref) => ref.watch(sellerApiProvider).dashboard(),
);
final earningsProvider = FutureProvider.autoDispose<Earnings>(
  (ref) => ref.watch(sellerApiProvider).earnings(),
);
final payoutsProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>(
  (ref) => ref.watch(sellerApiProvider).payouts(),
);

class _Tile extends StatelessWidget {
  const _Tile(this.title, this.value);

  final String title;
  final String value;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: Theme.of(context).textTheme.labelMedium),
          const SizedBox(height: 6),
          Text(value, style: Theme.of(context).textTheme.titleLarge),
        ],
      ),
    ),
  );
}

class DashboardScreen extends ConsumerWidget {
  const DashboardScreen({super.key, required this.onOpenOrders});

  final VoidCallback onOpenOrders;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final d = ref.watch(dashboardProvider);
    return d.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => ErrorView(error: e, onRetry: () => ref.invalidate(dashboardProvider)),
      data: (d) => RefreshIndicator(
        onRefresh: () async => ref.invalidate(dashboardProvider),
        child: ListView(
          padding: const EdgeInsets.all(12),
          children: [
            if (d.pending > 0)
              Card(
                color: Theme.of(context).colorScheme.primaryContainer,
                child: ListTile(
                  key: const Key('pending-orders'),
                  leading: const Icon(Icons.notifications_active_outlined),
                  title: Text('${d.pending} new order${d.pending == 1 ? '' : 's'} to accept'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: onOpenOrders,
                ),
              ),
            Text('Last 30 days', style: Theme.of(context).textTheme.titleSmall),
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              childAspectRatio: 1.9,
              children: [
                _Tile('Orders', '${d.orders}'),
                _Tile('Sales', rupees(d.sales)),
                _Tile('Your earnings', rupees(d.earnings)),
                _Tile('Available to pay out', rupees(d.balance.available)),
              ],
            ),
            if (d.topProducts.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('Top products', style: Theme.of(context).textTheme.titleSmall),
              for (final p in d.topProducts)
                ListTile(
                  title: Text(p['name'] as String),
                  subtitle: Text('${p['units']} sold'),
                  trailing: Text(rupees(p['sales'] as String)),
                ),
            ],
          ],
        ),
      ),
    );
  }
}

const _kinds = {
  'earning': 'Delivered order',
  'reversal': 'Customer return',
  'payout': 'Payout',
  'adjustment': 'Adjustment',
};

class EarningsScreen extends ConsumerWidget {
  const EarningsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final e = ref.watch(earningsProvider);
    final payouts = ref.watch(payoutsProvider).value ?? const [];
    return e.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (err, _) => ErrorView(error: err, onRetry: () => ref.invalidate(earningsProvider)),
      data: (e) => RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(earningsProvider);
          ref.invalidate(payoutsProvider);
        },
        child: ListView(
          padding: const EdgeInsets.all(12),
          children: [
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              childAspectRatio: 1.9,
              children: [
                _Tile('Available', rupees(e.balance.available)),
                _Tile('On hold (return window)', rupees(e.balance.held)),
                _Tile('Paid out', rupees(e.balance.paidOut)),
                _Tile('Lifetime earnings', rupees(e.balance.lifetime)),
              ],
            ),
            const Padding(
              padding: EdgeInsets.all(8),
              child: Text(
                'Earnings are held until the return window ends, then the store pays them to '
                'your bank account.',
              ),
            ),
            Text('Activity', style: Theme.of(context).textTheme.titleSmall),
            if (e.entries.isEmpty) const ListTile(title: Text('No activity yet.')),
            for (final x in e.entries)
              ListTile(
                dense: true,
                title: Text(_kinds[x['kind']] ?? x['kind'] as String),
                subtitle: Text(
                  '${x['reference']} · ${(x['created_at'] as String).split('T').first}',
                ),
                trailing: Text(rupees(x['amount'] as String)),
              ),
            if (payouts.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text('Payouts', style: Theme.of(context).textTheme.titleSmall),
              for (final p in payouts)
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.account_balance_outlined),
                  title: Text(rupees(p['amount'] as String)),
                  subtitle: Text('UTR ${p['reference']}'),
                  trailing: Text((p['created_at'] as String).split('T').first),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
