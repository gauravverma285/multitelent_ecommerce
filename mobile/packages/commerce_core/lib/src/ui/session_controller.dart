import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_exception.dart';
import '../models/models.dart';
import '../providers.dart';
import '../push.dart';

/// Signed-in user (or null). Shared by both apps.
class SessionController extends AsyncNotifier<AppUser?> {
  @override
  Future<AppUser?> build() async {
    // Re-evaluate when the API layer reports an expired session.
    ref.watch(sessionExpiryProvider);
    final auth = ref.watch(authRepositoryProvider);
    if (!await auth.hasSession()) return null;
    try {
      return await auth.me();
    } on ApiException catch (e) {
      if (e.isUnauthorized) return null;
      rethrow;
    }
  }

  /// Throws [ApiException] on failure so the form can show field errors.
  Future<void> login(String email, String password) async {
    final user = await ref.read(authRepositoryProvider).login(email: email, password: password);
    state = AsyncData(user);
  }

  Future<void> register({
    required String email,
    required String password,
    String firstName = '',
    String lastName = '',
  }) async {
    final user = await ref
        .read(authRepositoryProvider)
        .register(email: email, password: password, firstName: firstName, lastName: lastName);
    state = AsyncData(user);
  }

  /// Deletes the account on the server (which also drops this phone's push token) and signs out.
  Future<void> deleteAccount(String password) async {
    await ref.read(authRepositoryProvider).deleteAccount(password);
    state = const AsyncData(null);
  }

  Future<void> logout() async {
    // Stop pushes to this phone first, while the session can still authenticate the call.
    await ref.read(pushRegistrationProvider).unregister();
    await ref.read(authRepositoryProvider).logout();
    state = const AsyncData(null);
  }
}

final sessionProvider = AsyncNotifierProvider<SessionController, AppUser?>(SessionController.new);
