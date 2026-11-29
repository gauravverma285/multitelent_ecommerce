import 'package:dio/dio.dart';

/// Backend error envelope: `{type, code, detail, fields, request_id}`.
class ApiException implements Exception {
  ApiException({
    required this.status,
    required this.code,
    required this.message,
    this.fields = const {},
    this.requestId,
  });

  factory ApiException.fromDio(DioException error) {
    final response = error.response;
    final data = response?.data;
    if (data is Map<String, dynamic>) {
      final rawFields = data['fields'];
      return ApiException(
        status: response?.statusCode ?? 0,
        code: data['code'] as String? ?? 'error',
        message: data['detail'] as String? ?? 'Request failed.',
        fields: rawFields is Map
            ? rawFields.map(
                (k, v) => MapEntry(k.toString(), (v as List).map((e) => e.toString()).toList()),
              )
            : const {},
        requestId: data['request_id'] as String?,
      );
    }
    final offline =
        error.type == DioExceptionType.connectionError ||
        error.type == DioExceptionType.connectionTimeout;
    return ApiException(
      status: response?.statusCode ?? 0,
      code: offline ? 'network_error' : 'error',
      message: offline ? 'Could not reach the store. Check your connection.' : 'Request failed.',
    );
  }

  final int status;
  final String code;
  final String message;
  final Map<String, List<String>> fields;
  final String? requestId;

  bool get isUnauthorized => status == 401;

  @override
  String toString() => 'ApiException($status, $code): $message';
}
