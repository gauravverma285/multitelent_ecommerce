import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';
import 'package:url_launcher/url_launcher.dart';

/// Phase 14 screens: points, invite friends, offers and updates, gift card balance; and the
/// points and gift card parts of the cart and checkout. Everything is decided by the server.

bool storeHas(WidgetRef ref, String module) =>
    ref.watch(storeBootstrapProvider).value?.hasModule(module) ?? false;

String _currency(WidgetRef ref) => ref.watch(storeBootstrapProvider).value?.currency ?? 'INR';

String _date(DateTime d) {
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];
  final l = d.toLocal();
  return '${l.day} ${months[l.month - 1]} ${l.year}';
}

String _errorText(Object e) => e is ApiException ? e.message : 'Could not load. Try again.';

Widget _async<T>(AsyncValue<T> v, Widget Function(T) data) => v.when(
  data: data,
  loading: () => const Center(child: CircularProgressIndicator()),
  error: (e, _) => Center(
    child: Padding(padding: const EdgeInsets.all(24), child: Text(_errorText(e))),
  ),
);

Widget _message(String text) => Center(
  child: Padding(
    padding: const EdgeInsets.all(24),
    child: Text(text, textAlign: TextAlign.center),
  ),
);

class PointsScreen extends ConsumerWidget {
  const PointsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final currency = _currency(ref);
    return Scaffold(
      appBar: AppBar(title: const Text('Your points')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(loyaltyProvider.future),
        child: _async(ref.watch(loyaltyProvider), (d) {
          if (!d.enabled || !d.signedIn) return _message('This store does not give points.');
          final theme = Theme.of(context).textTheme;
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Row(
                children: [
                  Expanded(
                    child: _Stat(
                      label: 'To spend',
                      value: '${d.balance}',
                      key: const Key('points-balance'),
                    ),
                  ),
                  Expanded(
                    child: _Stat(
                      label: 'Pending',
                      value: '${d.pending}',
                      key: const Key('points-pending'),
                    ),
                  ),
                ],
              ),
              if (d.balance > 0)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('Worth ${formatPrice(d.value, currency)} off your next order.'),
                ),
              if (d.pending > 0)
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text(
                    'Pending points become yours once the return period for the order has passed.',
                  ),
                ),
              if (d.nextExpiryAt != null && d.nextExpiryPoints > 0)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('${d.nextExpiryPoints} points expire on ${_date(d.nextExpiryAt!)}.'),
                ),
              const SizedBox(height: 16),
              Text('History', style: theme.titleMedium),
              if (d.entries.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('Earn ${d.pointsPer100} points for every ₹100 you spend.'),
                ),
              for (final e in d.entries)
                ListTile(
                  key: Key('points-entry-${e.id}'),
                  contentPadding: EdgeInsets.zero,
                  title: Text(e.label),
                  subtitle: Text(
                    [
                      _date(e.createdAt),
                      if (e.orderNumber.isNotEmpty) 'Order ${e.orderNumber}',
                      if (e.statusLabel.isNotEmpty) e.statusLabel,
                    ].join(' · '),
                  ),
                  trailing: Text(
                    signedPoints(e.points),
                    style: TextStyle(
                      fontWeight: FontWeight.w600,
                      decoration: e.status == 'cancelled' ? TextDecoration.lineThrough : null,
                    ),
                  ),
                ),
            ],
          );
        }),
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat({super.key, required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label, style: Theme.of(context).textTheme.bodySmall),
      Text(value, style: Theme.of(context).textTheme.headlineSmall),
    ],
  );
}

class ReferralsScreen extends ConsumerWidget {
  const ReferralsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final host = ref.watch(tenantConfigProvider).tenantHost;
    final store = ref.watch(storeBootstrapProvider).value?.name ?? '';
    return Scaffold(
      appBar: AppBar(title: const Text('Invite friends')),
      body: _async(ref.watch(referralsProvider), (d) {
        if (!d.enabled || d.code.isEmpty) return _message('This store has no referral offer.');
        final link = 'https://$host${d.linkPath}';
        final text = d.shareText(link, store);
        final theme = Theme.of(context).textTheme;
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(
              [
                if (d.friendOffer.isNotEmpty)
                  'Friends who join with your link get ${d.friendOffer}.',
                if (d.referrerOffer.isNotEmpty)
                  'You get ${d.referrerOffer} for each friend once their first order has passed '
                      'the return period.',
              ].join(' '),
            ),
            const SizedBox(height: 16),
            Text('Your code', style: theme.bodySmall),
            SelectableText(
              d.code,
              key: const Key('referral-code'),
              style: theme.headlineSmall?.copyWith(letterSpacing: 2, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 8),
            Text('Your link', style: theme.bodySmall),
            SelectableText(link, key: const Key('referral-link')),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                FilledButton.icon(
                  key: const Key('referral-share'),
                  icon: const Icon(Icons.share),
                  label: const Text('Share'),
                  onPressed: () => SharePlus.instance.share(
                    ShareParams(text: text, subject: 'An invitation to $store'),
                  ),
                ),
                OutlinedButton.icon(
                  key: const Key('referral-copy'),
                  icon: const Icon(Icons.copy),
                  label: const Text('Copy link'),
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: link));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context)
                          .showSnackBar(const SnackBar(content: Text('Link copied')));
                    }
                  },
                ),
                OutlinedButton(
                  onPressed: () => launchUrl(
                    Uri.parse('https://wa.me/?text=${Uri.encodeComponent(text)}'),
                    mode: LaunchMode.externalApplication,
                  ),
                  child: const Text('WhatsApp'),
                ),
              ],
            ),
            const SizedBox(height: 24),
            Text('Friends', style: theme.titleMedium),
            if (d.referrals.isEmpty)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text('No friends have joined yet.'),
              ),
            for (final r in d.referrals)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(r.friend),
                subtitle: Text([r.statusLabel, if (r.reward.isNotEmpty) r.reward].join(' · ')),
                trailing: Text(_date(r.createdAt)),
              ),
          ],
        );
      }),
    );
  }
}

/// Offers by email and WhatsApp, and order updates on WhatsApp, each with its own switch.
class OffersScreen extends ConsumerStatefulWidget {
  const OffersScreen({super.key});

  @override
  ConsumerState<OffersScreen> createState() => _OffersScreenState();
}

class _OffersScreenState extends ConsumerState<OffersScreen> {
  final _offersNumber = TextEditingController();
  final _updatesNumber = TextEditingController();
  bool _busy = false;
  String? _error;
  bool _filled = false;

  @override
  void dispose() {
    _offersNumber.dispose();
    _updatesNumber.dispose();
    super.dispose();
  }

  Future<void> _save(Future<void> Function(GrowthRepository repo) call) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await call(ref.read(growthRepositoryProvider));
    } on ApiException catch (e) {
      final field = [...?e.fields['whatsapp_number'], ...?e.fields['phone']];
      if (mounted) setState(() => _error = field.isNotEmpty ? field.join(' ') : e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final campaigns = storeHas(ref, campaignsModule);
    final whatsapp = storeHas(ref, whatsappModule);
    final offers = campaigns ? ref.watch(marketingChoicesProvider) : null;
    final updates = whatsapp ? ref.watch(whatsappUpdatesProvider) : null;
    final o = offers?.value;
    final u = updates?.value;
    if (!_filled && (offers == null || o != null) && (updates == null || u != null)) {
      _filled = true;
      _offersNumber.text = o?.whatsappNumber ?? '';
      _updatesNumber.text = u?.phone ?? '';
    }
    final loading = (offers?.isLoading ?? false) || (updates?.isLoading ?? false);
    final failed = offers?.error ?? updates?.error;
    final showOffers = o != null && o.available;
    final showUpdates = u != null && u.offered;
    return Scaffold(
      appBar: AppBar(title: const Text('Offers and updates')),
      body: loading
          ? const Center(child: CircularProgressIndicator())
          : failed != null
          ? _message(_errorText(failed))
          : !showOffers && !showUpdates
          ? _message('This store does not send offers or WhatsApp updates.')
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Text(
                      _error!,
                      key: const Key('offers-error'),
                      style: const TextStyle(color: Colors.red),
                    ),
                  ),
                if (showOffers) ...[
                  Text('Offers', style: Theme.of(context).textTheme.titleMedium),
                  const Text('News and offers from us. Order emails and updates are not affected.'),
                  SwitchListTile(
                    key: const Key('offers-email'),
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Email me offers'),
                    subtitle: Text('To ${o.emailAddress}'),
                    value: o.email,
                    onChanged: _busy
                        ? null
                        : (v) => _save((r) async {
                            await r.setMarketing(email: v);
                            ref.invalidate(marketingChoicesProvider);
                          }),
                  ),
                  if (o.whatsappOffered) ...[
                    SwitchListTile(
                      key: const Key('offers-whatsapp'),
                      contentPadding: EdgeInsets.zero,
                      title: const Text('WhatsApp me offers'),
                      subtitle: const Text('Reply STOP to any message to stop them.'),
                      value: o.whatsapp,
                      onChanged: _busy
                          ? null
                          : (v) => _save((r) async {
                              await r.setMarketing(
                                whatsapp: v,
                                whatsappNumber: _offersNumber.text.trim(),
                              );
                              ref.invalidate(marketingChoicesProvider);
                            }),
                    ),
                    TextField(
                      key: const Key('offers-whatsapp-number'),
                      controller: _offersNumber,
                      keyboardType: TextInputType.phone,
                      autofillHints: const [AutofillHints.telephoneNumber],
                      decoration: const InputDecoration(labelText: 'WhatsApp number for offers'),
                    ),
                  ],
                  const SizedBox(height: 24),
                ],
                if (showUpdates) ...[
                  Text('Order updates', style: Theme.of(context).textTheme.titleMedium),
                  SwitchListTile(
                    key: const Key('updates-whatsapp'),
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Order updates on WhatsApp'),
                    subtitle: const Text('Confirmation, shipping and delivery messages.'),
                    value: u.optedIn,
                    onChanged: _busy
                        ? null
                        : (v) => _save((r) async {
                            await r.setWhatsappUpdates(
                              optedIn: v,
                              phone: _updatesNumber.text.trim(),
                            );
                            ref.invalidate(whatsappUpdatesProvider);
                          }),
                  ),
                  TextField(
                    key: const Key('updates-whatsapp-number'),
                    controller: _updatesNumber,
                    keyboardType: TextInputType.phone,
                    autofillHints: const [AutofillHints.telephoneNumber],
                    decoration: const InputDecoration(labelText: 'WhatsApp number for updates'),
                  ),
                ],
              ],
            ),
    );
  }
}

/// Check a gift card's balance (no account needed).
class GiftCardBalanceScreen extends ConsumerStatefulWidget {
  const GiftCardBalanceScreen({super.key});

  @override
  ConsumerState<GiftCardBalanceScreen> createState() => _GiftCardBalanceScreenState();
}

class _GiftCardBalanceScreenState extends ConsumerState<GiftCardBalanceScreen> {
  final _code = TextEditingController();
  GiftCardBalance? _result;
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    final code = _code.text.trim();
    if (code.isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
      _result = null;
    });
    try {
      final r = await ref.read(growthRepositoryProvider).giftCardBalance(code);
      if (mounted) setState(() => _result = r);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.fields['code']?.join(' ') ?? e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _result;
    final theme = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Gift card balance')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          TextField(
            key: const Key('gift-balance-code'),
            controller: _code,
            autocorrect: false,
            enableSuggestions: false,
            textCapitalization: TextCapitalization.characters,
            maxLength: 24,
            decoration: InputDecoration(
              labelText: 'Gift card code',
              hintText: 'XXXX-XXXX-XXXX-XXXX',
              errorText: _error,
            ),
            onSubmitted: (_) => _check(),
          ),
          FilledButton(
            key: const Key('gift-balance-check'),
            onPressed: _busy ? null : _check,
            child: Text(_busy ? 'Checking…' : 'Check balance'),
          ),
          if (r != null)
            Card(
              key: const Key('gift-balance-result'),
              margin: const EdgeInsets.only(top: 16),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Card ending ${r.last4}'),
                    Text(
                      formatPrice(r.balance, r.currency.isEmpty ? _currency(ref) : r.currency),
                      style: theme.headlineSmall,
                    ),
                    if (r.problem.isNotEmpty)
                      Text(r.problem, style: const TextStyle(color: Colors.red))
                    else if (r.expiresOn != null)
                      Text('Use it by ${_date(r.expiresOn!)}.'),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// "Use N points" on the cart and at checkout; the server decides how many.
class PointsChoice extends ConsumerStatefulWidget {
  const PointsChoice({super.key, required this.cart});

  final Cart cart;

  @override
  ConsumerState<PointsChoice> createState() => _PointsChoiceState();
}

class _PointsChoiceState extends ConsumerState<PointsChoice> {
  bool _busy = false;
  String? _error;

  @override
  Widget build(BuildContext context) {
    final p = widget.cart.points;
    if (p == null || p.available <= 0) return const SizedBox.shrink();
    if (p.usable <= 0 && !p.using) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Text(
          'You have ${p.available} points. ${p.problem}'.trim(),
          key: const Key('points-problem'),
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        CheckboxListTile(
          key: const Key('points-use'),
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          title: Text(pointsChoiceLabel(p.usable, formatPrice(p.value, _currency(ref)))),
          subtitle: Text('You have ${p.available} points.'),
          value: p.using,
          onChanged: _busy
              ? null
              : (v) async {
                  setState(() {
                    _busy = true;
                    _error = null;
                  });
                  try {
                    await ref.read(orderRepositoryProvider).usePoints(v ?? false);
                    ref.invalidate(cartProvider);
                  } on ApiException catch (e) {
                    if (mounted) setState(() => _error = e.message);
                  } finally {
                    if (mounted) setState(() => _busy = false);
                  }
                },
        ),
        if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
      ],
    );
  }
}

/// Gift cards at checkout: what each pays, and the code box.
class GiftCardsBox extends ConsumerStatefulWidget {
  const GiftCardsBox({super.key, required this.cart});

  final Cart cart;

  @override
  ConsumerState<GiftCardsBox> createState() => _GiftCardsBoxState();
}

class _GiftCardsBoxState extends ConsumerState<GiftCardsBox> {
  final _code = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<Cart> Function(OrderRepository repo) call, {bool clear = false}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await call(ref.read(orderRepositoryProvider));
      if (clear) _code.clear();
      ref.invalidate(cartProvider);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.fields['code']?.join(' ') ?? e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final currency = _currency(ref);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final g in widget.cart.giftCards)
          ListTile(
            key: Key('gift-card-${g.last4}'),
            contentPadding: EdgeInsets.zero,
            title: Text('Gift card •••• ${g.last4}'),
            subtitle: g.problem.isNotEmpty
                ? Text(g.problem, style: const TextStyle(color: Colors.red))
                : Text('${formatPrice(g.balance, currency)} on the card'),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text('−${formatPrice(g.applied, currency)}'),
                IconButton(
                  tooltip: 'Remove gift card ${g.last4}',
                  icon: const Icon(Icons.close),
                  onPressed: _busy ? null : () => _run((r) => r.removeGiftCard(g.id)),
                ),
              ],
            ),
          ),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: TextField(
                key: const Key('gift-card-code'),
                controller: _code,
                autocorrect: false,
                enableSuggestions: false,
                textCapitalization: TextCapitalization.characters,
                decoration: InputDecoration(
                  labelText: 'Gift card code',
                  hintText: 'XXXX-XXXX-XXXX-XXXX',
                  errorText: _error,
                ),
              ),
            ),
            const SizedBox(width: 8),
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: OutlinedButton(
                key: const Key('gift-card-apply'),
                onPressed: _busy
                    ? null
                    : () {
                        final code = _code.text.trim();
                        if (code.isNotEmpty) _run((r) => r.addGiftCard(code), clear: true);
                      },
                child: const Text('Apply'),
              ),
            ),
          ],
        ),
      ],
    );
  }
}
