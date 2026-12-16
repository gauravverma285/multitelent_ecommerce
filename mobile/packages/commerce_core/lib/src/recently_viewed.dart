import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'catalog.dart';
import 'providers.dart';
import 'ui/session_controller.dart';

/// Recently viewed products.
///
/// Guests: product ids on the device (newest first, last [recentLimit]), one list per store.
/// Signed in: kept by the store (`/account/recently-viewed`, last 50); the device list is sent
/// there the first time it is read or written while signed in, then emptied. Cards always come
/// from the store API, so only live products of this store are shown.
const recentLimit = 20;

abstract class RecentViewStore {
  Future<List<String>> read();
  Future<void> write(List<String> ids);
}

class SecureRecentViewStore implements RecentViewStore {
  SecureRecentViewStore({required String tenantHost, FlutterSecureStorage? storage})
    : _key = 'recent.$tenantHost',
      _storage = storage ?? const FlutterSecureStorage();

  final String _key;
  final FlutterSecureStorage _storage;
  static final _id = RegExp(r'^[0-9a-f-]{36}$');

  @override
  Future<List<String>> read() async {
    try {
      final raw = jsonDecode(await _storage.read(key: _key) ?? '[]');
      return raw is List
          ? raw.whereType<String>().where(_id.hasMatch).take(recentLimit).toList()
          : const [];
    } on FormatException {
      return const [];
    }
  }

  @override
  Future<void> write(List<String> ids) => ids.isEmpty
      ? _storage.delete(key: _key)
      : _storage.write(key: _key, value: jsonEncode(ids.take(recentLimit).toList()));
}

/// For tests and previews.
class InMemoryRecentViewStore implements RecentViewStore {
  InMemoryRecentViewStore([List<String> ids = const []]) : ids = [...ids];

  List<String> ids;

  @override
  Future<List<String>> read() async => [...ids];

  @override
  Future<void> write(List<String> ids) async => this.ids = [...ids];
}

final recentViewStoreProvider = Provider<RecentViewStore>(
  (ref) => SecureRecentViewStore(tenantHost: ref.watch(tenantConfigProvider).tenantHost),
);

class RecentlyViewedRepository {
  RecentlyViewedRepository(this._client, this._store);

  final ApiClient _client;
  final RecentViewStore _store;
  static const _p = '/api/v1/store';

  Future<T> _guard<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  static List<ProductCard> _cards(Object? data) => [
    for (final i in (data as List?) ?? const [])
      ProductCard.fromJson((i as Map)['product'] as Map<String, dynamic>),
  ];

  Future<List<ProductCard>> _send(List<String> ids) => _guard(() async {
    final res = await _client.dio.post<List<dynamic>>(
      '$_p/account/recently-viewed',
      data: {'products': ids.take(recentLimit).toList()},
    );
    await _store.write(const []);
    return _cards(res.data);
  });

  Future<List<ProductCard>> list({required bool signedIn}) async {
    final local = await _store.read();
    if (signedIn) {
      if (local.isNotEmpty) return _send(local);
      return _guard(() async {
        return _cards((await _client.dio.get<List<dynamic>>('$_p/account/recently-viewed')).data);
      });
    }
    if (local.isEmpty) return const [];
    return _guard(() async {
      final res = await _client.dio.get<Map<String, dynamic>>(
        '$_p/catalog/products',
        queryParameters: {'ids': local.join(','), 'page_size': recentLimit},
      );
      final byId = {
        for (final p in res.data!['results'] as List)
          (p as Map)['id'] as String: ProductCard.fromJson(p.cast<String, dynamic>()),
      };
      return [
        for (final id in local)
          if (byId[id] != null) byId[id]!,
      ];
    });
  }

  Future<void> record(String productId, {required bool signedIn}) async {
    final ids = [productId, ...(await _store.read()).where((i) => i != productId)];
    if (signedIn) {
      await _send(ids);
    } else {
      await _store.write(ids.take(recentLimit).toList());
    }
  }

  Future<void> clear({required bool signedIn}) async {
    await _store.write(const []);
    if (signedIn) {
      await _guard(() => _client.dio.delete<void>('$_p/account/recently-viewed'));
    }
  }
}

final recentlyViewedRepositoryProvider = Provider<RecentlyViewedRepository>(
  (ref) =>
      RecentlyViewedRepository(ref.watch(apiClientProvider), ref.watch(recentViewStoreProvider)),
);

bool _signedIn(Ref ref) => ref.watch(sessionProvider).value != null;

/// Newest first. Re-read after signing in or out.
final recentlyViewedProvider = FutureProvider<List<ProductCard>>(
  (ref) => ref.watch(recentlyViewedRepositoryProvider).list(signedIn: _signedIn(ref)),
);

/// Records a product view and refreshes the list. Failures are ignored: the list is a
/// convenience only.
Future<void> recordProductView(WidgetRef ref, String productId) async {
  try {
    await ref
        .read(recentlyViewedRepositoryProvider)
        .record(productId, signedIn: ref.read(sessionProvider).value != null);
  } on Object {
    return;
  }
  ref.invalidate(recentlyViewedProvider);
}
