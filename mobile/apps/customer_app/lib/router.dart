import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'screens/account_screen.dart';
import 'screens/login_screen.dart';
import 'screens/register_screen.dart';
import 'screens/shop_screens.dart';

/// Routes that need a signed-in customer. Browsing stays public.
const _protected = {'/account', '/account/addresses', '/wishlist'};

final routerProvider = Provider<GoRouter>((ref) {
  final refresh = ValueNotifier<int>(0);
  ref.listen(sessionProvider, (_, _) => refresh.value++);
  ref.onDispose(refresh.dispose);

  return GoRouter(
    initialLocation: '/',
    refreshListenable: refresh,
    redirect: (context, state) {
      final session = ref.read(sessionProvider);
      if (session.isLoading) return null;
      final signedIn = session.value != null;
      final path = state.matchedLocation;
      if (!signedIn && _protected.contains(path)) return '/login?next=$path';
      if (signedIn && (path == '/login' || path == '/register')) return '/account';
      return null;
    },
    routes: [
      GoRoute(path: '/', builder: (_, _) => const HomeScreen()),
      GoRoute(
        path: '/login',
        builder: (_, state) => LoginScreen(next: state.uri.queryParameters['next']),
      ),
      GoRoute(path: '/register', builder: (_, _) => const RegisterScreen()),
      GoRoute(path: '/account', builder: (_, _) => const AccountScreen()),
      GoRoute(path: '/account/addresses', builder: (_, _) => const AddressesScreen()),
      GoRoute(path: '/wishlist', builder: (_, _) => const WishlistScreen()),
      GoRoute(path: '/categories', builder: (_, _) => const CategoriesScreen()),
      GoRoute(
        path: '/c/:slug',
        builder: (_, state) => ProductListScreen(category: state.pathParameters['slug']),
      ),
      GoRoute(
        path: '/search',
        builder: (_, state) =>
            ProductListScreen(initialQuery: state.uri.queryParameters['q'] ?? ''),
      ),
      GoRoute(
        path: '/p/:slug',
        builder: (_, state) => ProductScreen(slug: state.pathParameters['slug']!),
      ),
    ],
  );
});
