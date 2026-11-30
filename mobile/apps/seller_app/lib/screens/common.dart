import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';

final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');
final _money = RegExp(r'^\d{1,8}(\.\d{1,2})?$');

String? validateEmail(String? value) =>
    value != null && _emailPattern.hasMatch(value.trim()) ? null : 'Enter a valid email address.';

String? validateRequired(String? value) =>
    value == null || value.trim().isEmpty ? 'This field is required.' : null;

String? validatePrice(String? value) =>
    value != null && _money.hasMatch(value.trim()) ? null : 'Enter a price like 499 or 499.50.';

/// First server-side error for a field, if any.
String? fieldError(Object? error, String field) {
  if (error is ApiException) {
    final messages = error.fields[field];
    if (messages != null && messages.isNotEmpty) return messages.join(' ');
  }
  return null;
}

/// A message for errors that are not tied to a single form field.
String? generalError(Object? error) {
  if (error == null) return null;
  if (error is ApiException) {
    if (error.fields.isEmpty) return error.message;
    return error.fields.entries.map((e) => '${e.key}: ${e.value.join(' ')}').join('\n');
  }
  return 'Something went wrong. Please try again.';
}

String rupees(String? amount) {
  final v = double.tryParse(amount ?? '');
  if (v == null) return '—';
  final negative = v < 0;
  final parts = v.abs().toStringAsFixed(2).split('.');
  final digits = parts[0];
  // Indian grouping: last three digits, then pairs.
  final buf = StringBuffer();
  if (digits.length > 3) {
    final head = digits.substring(0, digits.length - 3);
    for (var i = 0; i < head.length; i++) {
      if (i > 0 && (head.length - i) % 2 == 0) buf.write(',');
      buf.write(head[i]);
    }
    buf.write(',');
    buf.write(digits.substring(digits.length - 3));
  } else {
    buf.write(digits);
  }
  return '${negative ? '-' : ''}₹$buf.${parts[1]}';
}

String label(String status) => status.replaceAll('_', ' ');

class ErrorView extends StatelessWidget {
  const ErrorView({super.key, required this.error, required this.onRetry});

  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(generalError(error) ?? 'Could not load.', textAlign: TextAlign.center),
          const SizedBox(height: 12),
          OutlinedButton(onPressed: onRetry, child: const Text('Try again')),
        ],
      ),
    ),
  );
}

void showSnack(BuildContext context, String text) =>
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
