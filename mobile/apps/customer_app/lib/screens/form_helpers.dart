import 'package:commerce_core/commerce_core.dart';

final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');
final _digitsOnly = RegExp(r'^\d+$');

String? validateEmail(String? value) =>
    value != null && _emailPattern.hasMatch(value.trim()) ? null : 'Enter a valid email address.';

String? validateRequired(String? value) =>
    value == null || value.isEmpty ? 'This field is required.' : null;

/// Mirrors the backend policy (min length 10, not all digits).
String? validateNewPassword(String? value) {
  if (value == null || value.length < 10) return 'Use at least 10 characters.';
  if (_digitsOnly.hasMatch(value)) return 'Password cannot be entirely numeric.';
  return null;
}

/// First server-side error for a field, if any.
String? fieldError(Object? error, String field) {
  if (error is ApiException) {
    final messages = error.fields[field];
    if (messages != null && messages.isNotEmpty) return messages.join(' ');
  }
  return null;
}

/// A message for errors that are not tied to a specific field.
String? generalError(Object? error) {
  if (error == null) return null;
  if (error is ApiException) return error.fields.isEmpty ? error.message : null;
  return 'Something went wrong. Please try again.';
}
