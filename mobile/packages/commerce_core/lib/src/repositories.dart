import 'package:dio/dio.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'auth/token_store.dart';
import 'models/models.dart';

Future<T> _guard<T>(Future<T> Function() call) async {
  try {
    return await call();
  } on DioException catch (e) {
    throw ApiException.fromDio(e);
  }
}

class BootstrapRepository {
  BootstrapRepository(this._client);

  final ApiClient _client;

  /// Public store configuration (tenant, branding, enabled modules).
  /// Always read from the store namespace: it is shared by every app.
  Future<StoreBootstrap> fetch() => _guard(() async {
    final res = await _client.dio.get<Map<String, dynamic>>('/api/v1/store/bootstrap');
    return StoreBootstrap.fromJson(res.data!);
  });
}

class AuthRepository {
  AuthRepository(this._client);

  final ApiClient _client;
  TokenStore get _tokens => _client.tokenStore;

  Future<bool> hasSession() async => (await _tokens.read()) != null;

  Future<AppUser> login({required String email, required String password}) => _guard(() async {
    final res = await _client.dio.post<Map<String, dynamic>>(
      _client.path('/auth/login'),
      data: {'email': email, 'password': password, 'token_transport': 'body'},
    );
    return _storeTokens(res.data!);
  });

  Future<AppUser> register({
    required String email,
    required String password,
    String firstName = '',
    String lastName = '',
  }) => _guard(() async {
    final res = await _client.dio.post<Map<String, dynamic>>(
      _client.path('/auth/register'),
      data: {
        'email': email,
        'password': password,
        'first_name': firstName,
        'last_name': lastName,
        'token_transport': 'body',
      },
    );
    return _storeTokens(res.data!);
  });

  Future<AppUser> me() => _guard(() async {
    final res = await _client.dio.get<Map<String, dynamic>>(_client.path('/auth/me'));
    return AppUser.fromJson(res.data!['user'] as Map<String, dynamic>);
  });

  /// Revokes the session server-side (best effort) and always clears tokens locally.
  Future<void> logout() async {
    final tokens = await _tokens.read();
    try {
      if (tokens != null) {
        await _client.dio.post<void>(
          _client.path('/auth/logout'),
          data: {'refresh_token': tokens.refreshToken},
        );
      }
    } on DioException {
      // Offline or already revoked: local sign-out still proceeds.
    } finally {
      await _tokens.clear();
    }
  }

  /// Deletes the shopper's account (store namespace only) and clears the tokens on success.
  /// Throws [ApiException] (for example `invalid_credentials`) and keeps the session otherwise.
  Future<void> deleteAccount(String password) => _guard(() async {
    await _client.dio.post<void>(_client.path('/account/delete'), data: {'password': password});
    await _tokens.clear();
  });

  Future<AppUser> _storeTokens(Map<String, dynamic> data) async {
    await _tokens.write(
      TokenPair(
        accessToken: data['access_token'] as String,
        refreshToken: data['refresh_token'] as String,
      ),
    );
    return AppUser.fromJson(data['user'] as Map<String, dynamic>);
  }
}
