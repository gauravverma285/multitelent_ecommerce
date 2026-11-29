import 'dart:async';

import 'package:dio/dio.dart';

import 'token_store.dart';

/// Adds the bearer token and transparently refreshes it.
///
/// * Concurrent 401s share ONE refresh call (single flight). This matters:
///   the backend rotates refresh tokens and treats reuse of an old one as
///   theft, revoking the whole session family.
/// * Auth endpoints are never retried.
/// * When refresh fails, tokens are cleared and [onSessionExpired] fires.
class AuthInterceptor extends Interceptor {
  AuthInterceptor({
    required this.tokenStore,
    required this.refreshDio,
    required this.realmPrefix,
    this.onSessionExpired,
  });

  final TokenStore tokenStore;

  /// A Dio instance WITHOUT this interceptor, used for refresh + retries.
  final Dio refreshDio;
  final String realmPrefix;
  final void Function()? onSessionExpired;

  Completer<String?>? _refreshing;

  static const _retriedFlag = 'auth_retried';

  bool _isAuthPath(String path) => path.contains('/auth/');

  @override
  Future<void> onRequest(RequestOptions options, RequestInterceptorHandler handler) async {
    if (!options.headers.containsKey('Authorization')) {
      final tokens = await tokenStore.read();
      if (tokens != null) {
        options.headers['Authorization'] = 'Bearer ${tokens.accessToken}';
      }
    }
    handler.next(options);
  }

  @override
  Future<void> onError(DioException err, ErrorInterceptorHandler handler) async {
    final request = err.requestOptions;
    final unauthorized = err.response?.statusCode == 401;
    if (!unauthorized || _isAuthPath(request.path) || request.extra[_retriedFlag] == true) {
      return handler.next(err);
    }

    final newAccess = await _refreshOnce();
    if (newAccess == null) return handler.next(err);

    try {
      final retryOptions = request.copyWith(
        headers: {...request.headers, 'Authorization': 'Bearer $newAccess'},
        extra: {...request.extra, _retriedFlag: true},
      );
      final response = await refreshDio.fetch<dynamic>(retryOptions);
      handler.resolve(response);
    } on DioException catch (e) {
      handler.next(e);
    }
  }

  Future<String?> _refreshOnce() {
    final pending = _refreshing;
    if (pending != null) return pending.future;
    final completer = Completer<String?>();
    _refreshing = completer;
    _doRefresh().then(completer.complete).whenComplete(() => _refreshing = null);
    return completer.future;
  }

  Future<String?> _doRefresh() async {
    final tokens = await tokenStore.read();
    if (tokens == null) return null;
    try {
      final response = await refreshDio.post<Map<String, dynamic>>(
        '$realmPrefix/auth/refresh',
        data: {'refresh_token': tokens.refreshToken},
      );
      final data = response.data ?? const {};
      final access = data['access_token'] as String?;
      final refresh = data['refresh_token'] as String?;
      if (access == null || refresh == null) throw StateError('Malformed refresh response');
      await tokenStore.write(TokenPair(accessToken: access, refreshToken: refresh));
      return access;
    } catch (_) {
      await tokenStore.clear();
      onSessionExpired?.call();
      return null;
    }
  }
}
