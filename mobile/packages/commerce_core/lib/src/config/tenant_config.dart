/// Build-time tenant configuration.
///
/// Every white-label build targets exactly one tenant host. The backend
/// resolves the tenant from the HTTP Host header, so the app never sends a
/// tenant id of its own.
///
/// Pass values with `--dart-define-from-file=tenants/<slug>.json`:
///
/// ```json
/// { "TENANT_HOST": "demo.platform.com" }
/// ```
///
/// For local development against a backend that is not reachable under the
/// tenant host (e.g. Android emulator -> `http://10.0.2.2:8000`), also set
/// `API_BASE_URL`; the app then sends `Host: <TENANT_HOST>` explicitly.
class TenantConfig {
  TenantConfig({required String tenantHost, Uri? apiBaseUrl})
    : tenantHost = _validated(tenantHost),
      apiBaseUrl = apiBaseUrl ?? Uri.https(_validated(tenantHost));

  static String _validated(String host) {
    if (!_hostPattern.hasMatch(host)) {
      throw ArgumentError.value(host, 'tenantHost', 'Invalid host name');
    }
    return host;
  }

  factory TenantConfig.fromEnvironment() {
    const host = String.fromEnvironment('TENANT_HOST');
    const base = String.fromEnvironment('API_BASE_URL');
    if (host.isEmpty) {
      throw StateError(
        'TENANT_HOST is not set. Run with --dart-define-from-file=tenants/<slug>.json',
      );
    }
    return TenantConfig(tenantHost: host, apiBaseUrl: base.isEmpty ? null : Uri.parse(base));
  }

  static final _hostPattern = RegExp(r'^[a-z0-9.-]{1,253}$');

  /// Public host of the store, e.g. `demo.platform.com`.
  final String tenantHost;

  /// Where API requests are sent. Defaults to `https://<tenantHost>`.
  final Uri apiBaseUrl;

  /// True when the API origin differs from the tenant host (development).
  bool get overridesHostHeader => apiBaseUrl.host != tenantHost;
}
