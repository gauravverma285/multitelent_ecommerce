import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../seller_api.dart';
import 'common.dart';

/// Phase 13: the seller's own Shiprocket or Delhivery accounts. Keys are typed here, encrypted
/// by the server and never shown again; an account is used for orders once a test passes and it
/// is enabled. The fields come from the server's provider registry, as in the store admin.
final courierAccountsProvider = FutureProvider.autoDispose<List<CourierAccount>>(
  (ref) => ref.watch(sellerApiProvider).courierAccounts(),
);

final courierProvidersProvider = FutureProvider.autoDispose<List<CourierProvider>>(
  (ref) => ref.watch(sellerApiProvider).courierProviders(),
);

const _statusText = {
  'draft': 'Not enabled',
  'active': 'In use',
  'disabled': 'Disabled',
  'error': 'Needs attention',
};

class CourierAccountsScreen extends ConsumerWidget {
  const CourierAccountsScreen({super.key});

  Future<void> _open(
    BuildContext context,
    WidgetRef ref,
    CourierProvider provider, [
    CourierAccount? account,
  ]) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => CourierAccountForm(provider: provider, account: account),
      ),
    );
    ref.invalidate(courierAccountsProvider);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final providers = ref.watch(courierProvidersProvider);
    final accounts = ref.watch(courierAccountsProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Courier accounts')),
      body: providers.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) =>
            ErrorView(error: e, onRetry: () => ref.invalidate(courierProvidersProvider)),
        data: (available) => accounts.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) =>
              ErrorView(error: e, onRetry: () => ref.invalidate(courierAccountsProvider)),
          data: (mine) {
            final byCode = {for (final p in available) p.code: p};
            return ListView(
              padding: const EdgeInsets.all(16),
              children: [
                const Text(
                  'Connect your own courier account to book pickups, print labels and track '
                  'parcels from your orders. The courier bills your account.',
                ),
                const SizedBox(height: 12),
                if (mine.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 8),
                    child: Text('No courier account yet.', key: Key('courier-none')),
                  ),
                for (final a in mine)
                  Card(
                    child: ListTile(
                      key: Key('courier-account-${a.id}'),
                      leading: const Icon(Icons.local_shipping_outlined),
                      title: Text(a.label),
                      subtitle: Text(
                        '${a.providerName}${a.mode == 'test' ? ' · test' : ''} · '
                        '${_statusText[a.status] ?? a.status}',
                      ),
                      trailing: const Icon(Icons.chevron_right),
                      onTap: byCode[a.provider] == null
                          ? null
                          : () => _open(context, ref, byCode[a.provider]!, a),
                    ),
                  ),
                const SizedBox(height: 16),
                if (available.isEmpty)
                  const Text('The store has not turned on courier accounts.')
                else
                  for (final p in available)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: OutlinedButton.icon(
                        key: Key('courier-connect-${p.code}'),
                        icon: const Icon(Icons.add),
                        label: Text('Connect ${p.name}'),
                        onPressed: () => _open(context, ref, p),
                      ),
                    ),
              ],
            );
          },
        ),
      ),
    );
  }
}

/// Text values for a provider's form, from a saved account (secrets always start empty).
({Map<String, String> credentials, Map<String, String> settings}) courierFormValues(
  CourierProvider provider, [
  CourierAccount? account,
]) {
  String text(Object? v) => v == null ? '' : '$v';
  return (
    credentials: {
      for (final f in provider.credentials) f.name: f.secret ? '' : (account?.values[f.name] ?? ''),
    },
    settings: {
      for (final f in provider.settings)
        f.name: account?.settings[f.name] == null
            ? (f.kind == 'boolean' ? 'false' : '')
            : text(account!.settings[f.name]),
    },
  );
}

Object? _convert(IntegrationField f, String raw) => switch (f.kind) {
  'boolean' => raw == 'true',
  'number' => raw.trim().isEmpty ? '' : num.tryParse(raw.trim()) ?? raw,
  _ => raw,
};

/// What to send: every field for a new account, only changed ones for a saved one; an empty
/// secret is never sent, so the saved one is kept.
({Map<String, String> credentials, Map<String, dynamic> settings}) courierChanges(
  CourierProvider provider,
  Map<String, String> credentials,
  Map<String, String> settings, [
  CourierAccount? account,
]) {
  final initial = account == null ? null : courierFormValues(provider, account);
  return (
    credentials: {
      for (final f in provider.credentials)
        if ((credentials[f.name] ?? '').isNotEmpty &&
            (f.secret || initial == null || initial.credentials[f.name] != credentials[f.name]))
          f.name: credentials[f.name]!,
    },
    settings: {
      for (final f in provider.settings)
        if (initial == null || initial.settings[f.name] != (settings[f.name] ?? ''))
          f.name: _convert(f, settings[f.name] ?? ''),
    },
  );
}

class CourierAccountForm extends ConsumerStatefulWidget {
  const CourierAccountForm({super.key, required this.provider, this.account});

  final CourierProvider provider;
  final CourierAccount? account;

  @override
  ConsumerState<CourierAccountForm> createState() => _CourierAccountFormState();
}

class _CourierAccountFormState extends ConsumerState<CourierAccountForm> {
  final _form = GlobalKey<FormState>();
  late CourierAccount? _account = widget.account;
  late final _label = TextEditingController(text: widget.account?.label ?? widget.provider.name);
  late String _mode = widget.account?.mode ?? widget.provider.modes.last;
  late final Map<String, TextEditingController> _creds;
  late final Map<String, String> _settings;
  late final Map<String, TextEditingController> _settingText;
  Object? _error;
  String? _notice;
  bool _busy = false;

  CourierProvider get _p => widget.provider;

  @override
  void initState() {
    super.initState();
    final v = courierFormValues(_p, widget.account);
    _creds = {for (final e in v.credentials.entries) e.key: TextEditingController(text: e.value)};
    _settings = Map.of(v.settings);
    _settingText = {
      for (final f in _p.settings)
        if (f.kind != 'boolean' && f.kind != 'choice')
          f.name: TextEditingController(text: v.settings[f.name]),
    };
  }

  @override
  void dispose() {
    _label.dispose();
    for (final c in [..._creds.values, ..._settingText.values]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _run(Future<CourierAccount?> Function(SellerApi api) call, String done) async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final a = await call(ref.read(sellerApiProvider));
      if (!mounted) return;
      setState(() {
        if (a != null) _account = a;
        _notice = done;
        for (final f in _p.credentials) {
          if (f.secret) _creds[f.name]!.clear();
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final settings = {
      ..._settings,
      for (final e in _settingText.entries) e.key: e.value.text.trim(),
    };
    final changes = courierChanges(
      _p,
      {for (final e in _creds.entries) e.key: e.value.text.trim()},
      settings,
      _account,
    );
    await _run(
      (api) => api.saveCourierAccount(
        id: _account?.id,
        provider: _p.code,
        label: _label.text.trim(),
        mode: _mode,
        credentials: changes.credentials,
        settings: changes.settings,
      ),
      'Saved. Test the connection next.',
    );
    if (mounted && _error == null) {
      setState(() => _settings.addAll(settings));
    }
  }

  Future<void> _delete() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Delete ${_account!.label}?'),
        content: const Text('Its saved keys are removed.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Keep')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Delete')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await ref.read(sellerApiProvider).deleteCourierAccount(_account!.id);
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String? _fieldError(String group, String name) =>
      fieldError(_error, '$group.$name') ?? fieldError(_error, name);

  Widget _credential(IntegrationField f) {
    final saved = _account?.secretsSet.contains(f.name) ?? false;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextFormField(
        key: Key('courier-credential-${f.name}'),
        controller: _creds[f.name],
        obscureText: f.secret,
        autocorrect: false,
        enableSuggestions: !f.secret,
        maxLength: f.maxLength,
        keyboardType: f.kind == 'email' ? TextInputType.emailAddress : TextInputType.text,
        decoration: InputDecoration(
          labelText: f.label,
          counterText: '',
          helperText: f.secret
              ? (saved ? 'Saved. Leave empty to keep it.' : (f.help.isEmpty ? null : f.help))
              : (f.help.isEmpty ? null : f.help),
          helperMaxLines: 3,
          errorText: _fieldError('credentials', f.name),
        ),
        validator: (v) => f.required && !(f.secret && saved) && (v == null || v.trim().isEmpty)
            ? 'This field is required.'
            : null,
      ),
    );
  }

  Widget _setting(IntegrationField f) {
    final error = _fieldError('settings', f.name);
    if (f.kind == 'boolean') {
      return SwitchListTile(
        key: Key('courier-setting-${f.name}'),
        contentPadding: EdgeInsets.zero,
        title: Text(f.label),
        subtitle: f.help.isEmpty ? null : Text(f.help),
        value: _settings[f.name] == 'true',
        onChanged: (v) => setState(() => _settings[f.name] = '$v'),
      );
    }
    if (f.kind == 'choice') {
      final value = _settings[f.name] ?? '';
      return Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: DropdownButtonFormField<String>(
          key: Key('courier-setting-${f.name}'),
          initialValue: value,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: f.label,
            helperText: f.help.isEmpty ? null : f.help,
            helperMaxLines: 3,
            errorText: error,
          ),
          items: [
            if (!f.required || !f.choices.any((c) => c.value == value))
              const DropdownMenuItem(value: '', child: Text('—')),
            for (final c in f.choices) DropdownMenuItem(value: c.value, child: Text(c.label)),
          ],
          onChanged: (v) => setState(() => _settings[f.name] = v ?? ''),
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextFormField(
        key: Key('courier-setting-${f.name}'),
        controller: _settingText[f.name],
        maxLength: f.maxLength,
        keyboardType: f.kind == 'number' ? TextInputType.number : TextInputType.text,
        decoration: InputDecoration(
          labelText: f.label,
          counterText: '',
          helperText: f.help.isEmpty ? null : f.help,
          helperMaxLines: 3,
          errorText: error,
        ),
        validator: (v) =>
            f.required && (v == null || v.trim().isEmpty) ? 'This field is required.' : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final a = _account;
    final message = generalError(_error);
    return Scaffold(
      appBar: AppBar(title: Text(a == null ? 'Connect ${_p.name}' : a.label)),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(_p.description),
            const SizedBox(height: 12),
            if (a?.unreadable ?? false)
              const _Banner(text: 'The saved keys cannot be read any more. Enter them again.'),
            if (a != null && a.lastCheckOk != null)
              _Banner(
                key: const Key('courier-last-test'),
                text: '${a.lastCheckOk! ? 'Test passed' : 'Test failed'}: ${a.lastCheckMessage}',
                ok: a.lastCheckOk!,
              ),
            if (message != null) _Banner(text: message),
            if (_notice != null && _error == null) _Banner(text: _notice!, ok: true),
            TextFormField(
              key: const Key('courier-label'),
              controller: _label,
              maxLength: 80,
              decoration: const InputDecoration(labelText: 'Name', counterText: ''),
              validator: validateRequired,
            ),
            const SizedBox(height: 12),
            if (_p.modes.length > 1) ...[
              DropdownButtonFormField<String>(
                key: const Key('courier-mode'),
                initialValue: _mode,
                decoration: const InputDecoration(
                  labelText: 'Mode',
                  helperText: "Test uses the courier's sandbox.",
                ),
                items: [
                  for (final m in _p.modes)
                    DropdownMenuItem(
                      value: m,
                      child: Text(m == 'test' ? 'Test (sandbox)' : 'Live'),
                    ),
                ],
                onChanged: (v) => setState(() => _mode = v ?? _mode),
              ),
              const SizedBox(height: 12),
            ],
            Text('Keys', style: Theme.of(context).textTheme.titleSmall),
            const SizedBox(height: 8),
            for (final f in _p.credentials) _credential(f),
            if (_p.settings.isNotEmpty) ...[
              Text('Settings', style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 8),
              for (final f in _p.settings) _setting(f),
            ],
            for (final n in _p.setupNotes)
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Text('• $n', style: Theme.of(context).textTheme.bodySmall),
              ),
            const SizedBox(height: 16),
            FilledButton(
              key: const Key('courier-save'),
              onPressed: _busy ? null : _save,
              child: Text(a == null ? 'Save account' : 'Save changes'),
            ),
            if (a != null) ...[
              OutlinedButton(
                key: const Key('courier-test'),
                onPressed: _busy
                    ? null
                    : () => _run((api) => api.testCourierAccount(a.id), 'Test finished.'),
                child: const Text('Test connection'),
              ),
              if (a.isOn)
                OutlinedButton(
                  key: const Key('courier-disable'),
                  onPressed: _busy
                      ? null
                      : () => _run((api) => api.enableCourierAccount(a.id, false), 'Disabled.'),
                  child: const Text('Disable'),
                )
              else
                OutlinedButton(
                  key: const Key('courier-enable'),
                  onPressed: _busy || a.lastCheckOk != true
                      ? null
                      : () => _run(
                          (api) => api.enableCourierAccount(a.id, true),
                          'Enabled. You can book it from your orders.',
                        ),
                  child: const Text('Enable'),
                ),
              if (!a.isOn && a.lastCheckOk != true)
                const Padding(
                  padding: EdgeInsets.only(top: 4),
                  child: Text('The account can be enabled once a test passes.'),
                ),
              TextButton(
                key: const Key('courier-delete'),
                onPressed: _busy ? null : _delete,
                child: const Text('Delete account'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _Banner extends StatelessWidget {
  const _Banner({super.key, required this.text, this.ok = false});

  final String text;
  final bool ok;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: ok ? scheme.secondaryContainer : scheme.errorContainer,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(
        text,
        style: TextStyle(color: ok ? scheme.onSecondaryContainer : scheme.onErrorContainer),
      ),
    );
  }
}

/// Book a courier for a seller order: choose the account, get rates, choose one, book.
/// Returns the updated order.
class CourierBookSheet extends ConsumerStatefulWidget {
  const CourierBookSheet({super.key, required this.order, required this.options});

  final SellerOrder order;
  final List<CourierOption> options;

  @override
  ConsumerState<CourierBookSheet> createState() => _CourierBookSheetState();
}

class _CourierBookSheetState extends ConsumerState<CourierBookSheet> {
  late String _account =
      (widget.options.where((o) => o.ready).firstOrNull ?? widget.options.first).account;
  final _weight = TextEditingController();
  final _length = TextEditingController();
  final _width = TextEditingController();
  final _height = TextEditingController();
  bool _pickup = true;
  CourierQuote? _quote;
  String? _chosen;
  Object? _error;
  bool _busy = false;

  CourierOption get _option => widget.options.firstWhere((o) => o.account == _account);

  @override
  void dispose() {
    for (final c in [_weight, _length, _width, _height]) {
      c.dispose();
    }
    super.dispose();
  }

  Map<String, dynamic> get _parcel => parcelBody(
    account: _account,
    weightG: _weight.text,
    lengthCm: _length.text,
    widthCm: _width.text,
    heightCm: _height.text,
  );

  void _changed() => setState(() {
    _quote = null;
    _chosen = null;
  });

  Future<void> _rates() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final q = await ref.read(sellerApiProvider).courierRates(widget.order.id, _parcel);
      if (mounted) {
        setState(() {
          _quote = q;
          _chosen = q.rates.firstOrNull?.code;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _book() async {
    final rate = _quote?.rates.where((r) => r.code == _chosen).firstOrNull;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final o = await ref.read(sellerApiProvider).act(widget.order.id, 'courier', {
        ..._parcel,
        'pickup': _pickup,
        if (rate != null) ...{'courier_code': rate.code, 'charge': rate.charge},
      });
      if (mounted) Navigator.of(context).pop(o);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _size(String key, String label, TextEditingController c) => Expanded(
    child: Padding(
      padding: const EdgeInsets.only(right: 8),
      child: TextField(
        key: Key(key),
        controller: c,
        keyboardType: TextInputType.number,
        decoration: InputDecoration(labelText: label),
        onChanged: (_) => _changed(),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final message = generalError(_error);
    final q = _quote;
    final ready = _option.ready;
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, MediaQuery.viewInsetsOf(context).bottom + 16),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Book a courier', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 12),
            if (message != null) ...[
              Text(message, style: TextStyle(color: Theme.of(context).colorScheme.error)),
              const SizedBox(height: 8),
            ],
            DropdownButtonFormField<String>(
              key: const Key('book-account'),
              initialValue: _account,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Courier account'),
              items: [
                for (final o in widget.options)
                  DropdownMenuItem(value: o.account, child: Text(o.label)),
              ],
              onChanged: (v) {
                _account = v ?? _account;
                _changed();
              },
            ),
            if (!ready) ...[
              const SizedBox(height: 8),
              Text(_option.note, key: const Key('book-not-ready')),
            ],
            const SizedBox(height: 8),
            Row(
              children: [
                _size('book-weight', 'Weight (g)', _weight),
                _size('book-length', 'L (cm)', _length),
                _size('book-width', 'W (cm)', _width),
                _size('book-height', 'H (cm)', _height),
              ],
            ),
            const Padding(
              padding: EdgeInsets.only(top: 4),
              child: Text('Leave empty to use the account’s default box.'),
            ),
            const SizedBox(height: 12),
            OutlinedButton(
              key: const Key('book-rates'),
              onPressed: _busy || !ready ? null : _rates,
              child: const Text('Get rates'),
            ),
            if (q != null) ...[
              const SizedBox(height: 8),
              Text(
                '${q.weightG} g · '
                '${q.collects ? 'courier collects ${rupees(q.codAmount)}' : 'prepaid'}',
                key: const Key('book-summary'),
              ),
              if (q.rates.isEmpty)
                const Text('No courier serves this address for this parcel.')
              else
                RadioGroup<String>(
                  groupValue: _chosen,
                  onChanged: (v) => setState(() => _chosen = v),
                  child: Column(
                    children: [
                      for (final r in q.rates)
                        RadioListTile<String>(
                          key: Key('book-rate-${r.code}'),
                          contentPadding: EdgeInsets.zero,
                          value: r.code,
                          title: Text(r.name),
                          subtitle: Text(r.eta),
                          secondary: Text(rupees(r.charge)),
                        ),
                    ],
                  ),
                ),
            ],
            SwitchListTile(
              key: const Key('book-pickup'),
              contentPadding: EdgeInsets.zero,
              title: const Text('Ask the courier to collect it'),
              value: _pickup,
              onChanged: (v) => setState(() => _pickup = v),
            ),
            FilledButton(
              key: const Key('book-confirm'),
              onPressed: _busy || !ready || (q != null && _chosen == null) ? null : _book,
              child: const Text('Book courier'),
            ),
            if (q == null)
              const Padding(
                padding: EdgeInsets.only(top: 4),
                child: Text('Without rates, the account’s own courier choice is used.'),
              ),
          ],
        ),
      ),
    );
  }
}
