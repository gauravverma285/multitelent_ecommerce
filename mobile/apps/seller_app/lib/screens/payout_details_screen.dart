import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../seller_api.dart';
import 'common.dart';

final payoutDetailsProvider = FutureProvider.autoDispose<PayoutDetails>(
  (ref) => ref.watch(sellerApiProvider).payoutDetails(),
);

/// Where the store's automatic payouts go: the bank account or a UPI id. The full account
/// number is never shown back; changing the bank needs it typed again.
class PayoutDetailsScreen extends ConsumerWidget {
  const PayoutDetailsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final d = ref.watch(payoutDetailsProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Payout details')),
      body: d.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorView(error: e, onRetry: () => ref.invalidate(payoutDetailsProvider)),
        data: (d) => PayoutDetailsForm(details: d),
      ),
    );
  }
}

class PayoutDetailsForm extends ConsumerStatefulWidget {
  const PayoutDetailsForm({super.key, required this.details});

  final PayoutDetails details;

  @override
  ConsumerState<PayoutDetailsForm> createState() => _PayoutDetailsFormState();
}

class _PayoutDetailsFormState extends ConsumerState<PayoutDetailsForm> {
  late String _method = widget.details.method;
  late final _name = TextEditingController(text: widget.details.bankAccountName);
  late final _ifsc = TextEditingController(text: widget.details.bankIfsc);
  final _number = TextEditingController();
  final _upi = TextEditingController();
  late PayoutDetails _current = widget.details;
  Object? _error;
  bool _busy = false;
  bool _saved = false;

  @override
  void dispose() {
    _name.dispose();
    _ifsc.dispose();
    _number.dispose();
    _upi.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _saved = false;
    });
    try {
      final d = await ref
          .read(sellerApiProvider)
          .savePayoutDetails(
            payoutDetailsBody(
              method: _method,
              name: _name.text,
              ifsc: _ifsc.text,
              accountNumber: _number.text,
              upiId: _upi.text,
            ),
          );
      if (!mounted) return;
      _number.clear();
      _upi.clear();
      setState(() {
        _current = d;
        _saved = true;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final locked = _current.locked;
    final general =
        _error != null &&
            fieldError(_error, 'bank_account_name') == null &&
            fieldError(_error, 'bank_ifsc') == null &&
            fieldError(_error, 'bank_account_number') == null &&
            fieldError(_error, 'upi_id') == null
        ? generalError(_error)
        : null;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: ListTile(
            key: const Key('payout-destination'),
            leading: const Icon(Icons.account_balance_outlined),
            title: const Text('Payouts go to'),
            subtitle: Text(_current.destination),
          ),
        ),
        if (locked)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 8),
            child: Text(
              'A payout to these details is being paid. You can change them when it is done.',
            ),
          ),
        if (_saved)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 8),
            child: Text('Payout details saved. We emailed you about the change.'),
          ),
        if (general != null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Text(general, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        const SizedBox(height: 8),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'bank', label: Text('Bank account')),
            ButtonSegment(value: 'upi', label: Text('UPI id')),
          ],
          selected: {_method},
          onSelectionChanged: locked ? null : (s) => setState(() => _method = s.first),
        ),
        const SizedBox(height: 16),
        if (_method == 'bank') ...[
          TextField(
            key: const Key('payout-bank-name'),
            controller: _name,
            enabled: !locked,
            decoration: InputDecoration(
              labelText: 'Account holder name',
              errorText: fieldError(_error, 'bank_account_name'),
            ),
          ),
          TextField(
            key: const Key('payout-bank-ifsc'),
            controller: _ifsc,
            enabled: !locked,
            textCapitalization: TextCapitalization.characters,
            decoration: InputDecoration(
              labelText: 'IFSC',
              errorText: fieldError(_error, 'bank_ifsc'),
            ),
          ),
          TextField(
            key: const Key('payout-bank-number'),
            controller: _number,
            enabled: !locked,
            keyboardType: TextInputType.number,
            obscureText: true,
            decoration: InputDecoration(
              labelText: 'Account number',
              helperText: 'Saved: ${_current.bankAccount}. Type it only to change the account.',
              errorText: fieldError(_error, 'bank_account_number'),
            ),
          ),
        ] else
          TextField(
            key: const Key('payout-upi'),
            controller: _upi,
            enabled: !locked,
            keyboardType: TextInputType.emailAddress,
            autocorrect: false,
            decoration: InputDecoration(
              labelText: 'UPI id',
              hintText: 'name@bank',
              helperText: _current.upiId.isEmpty ? null : 'Saved: ${_current.upiId}',
              errorText: fieldError(_error, 'upi_id'),
            ),
          ),
        const SizedBox(height: 20),
        FilledButton(
          key: const Key('payout-save'),
          onPressed: _busy || locked ? null : _save,
          child: const Text('Save payout details'),
        ),
      ],
    );
  }
}
