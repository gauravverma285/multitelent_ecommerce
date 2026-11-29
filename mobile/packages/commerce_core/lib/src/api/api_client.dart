import 'package:dio/dio.dart';

import '../auth/auth_interceptor.dart';
import '../auth/token_store.dart';
import '../config/tenant_config.dart';

/// Which backend API namespace an app talks to.
enum AppRealm {
  customer('/api/v1/store'),
  seller('/api/v1/seller');

  const AppRealm(this.prefix);

  final String prefix;
}

/// Configured HTTP client for one tenant + realm.
class ApiClient {
  ApiClient({
    required this.config,
    required this.realm,
    required this.tokenStore,
    void Function()? onSessionExpired,
    HttpClientAdapter? adapter,
  }) {
    BaseOptions options() => BaseOptions(
      baseUrl: config.apiBaseUrl.toString(),
      connectTimeout: const Duration(seconds: 10),
      receiveTimeout: const Duration(seconds: 20),
      contentType: Headers.jsonContentType,
      responseType: ResponseType.json,
      headers: {
        'Accept': 'application/json',
        // Development only: reach the backend via another origin while
        // still identifying the tenant by its host.
        if (config.overridesHostHeader) 'Host': config.tenantHost,
      },
    );

    _bare = Dio(options());
    dio = Dio(options());
    if (adapter != null) {
      _bare.httpClientAdapter = adapter;
      dio.httpClientAdapter = adapter;
    }
    dio.interceptors.add(
      AuthInterceptor(
        tokenStore: tokenStore,
        refreshDio: _bare,
        realmPrefix: realm.prefix,
        onSessionExpired: onSessionExpired,
      ),
    );
  }

  final TenantConfig config;
  final AppRealm realm;
  final TokenStore tokenStore;

  /// Authenticated client (bearer token + automatic refresh).
  late final Dio dio;
  late final Dio _bare;

  String path(String relative) => '${realm.prefix}$relative';
}
