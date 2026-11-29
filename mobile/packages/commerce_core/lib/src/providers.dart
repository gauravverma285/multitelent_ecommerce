import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_client.dart';
import 'auth/token_store.dart';
import 'config/tenant_config.dart';
import 'models/models.dart';
import 'repositories.dart';

/// Must be overridden in each app's `main()`.
final tenantConfigProvider = Provider<TenantConfig>(
  (ref) => throw UnimplementedError('Override tenantConfigProvider in main()'),
);

/// Must be overridden in each app's `main()`.
final appRealmProvider = Provider<AppRealm>(
  (ref) => throw UnimplementedError('Override appRealmProvider in main()'),
);

final tokenStoreProvider = Provider<TokenStore>((ref) {
  final config = ref.watch(tenantConfigProvider);
  return SecureTokenStore(tenantHost: config.tenantHost, realm: ref.watch(appRealmProvider).name);
});

/// Incremented when the session expires so the UI can return to sign-in.
class SessionExpiry extends Notifier<int> {
  @override
  int build() => 0;

  void expired() => state++;
}

final sessionExpiryProvider = NotifierProvider<SessionExpiry, int>(SessionExpiry.new);

final apiClientProvider = Provider<ApiClient>((ref) {
  return ApiClient(
    config: ref.watch(tenantConfigProvider),
    realm: ref.watch(appRealmProvider),
    tokenStore: ref.watch(tokenStoreProvider),
    onSessionExpired: () => ref.read(sessionExpiryProvider.notifier).expired(),
  );
});

final bootstrapRepositoryProvider = Provider<BootstrapRepository>(
  (ref) => BootstrapRepository(ref.watch(apiClientProvider)),
);

final authRepositoryProvider = Provider<AuthRepository>(
  (ref) => AuthRepository(ref.watch(apiClientProvider)),
);

final storeBootstrapProvider = FutureProvider<StoreBootstrap>(
  (ref) => ref.watch(bootstrapRepositoryProvider).fetch(),
);
