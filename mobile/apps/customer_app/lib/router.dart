import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'screens/account_screen.dart';
import 'screens/compare_screen.dart';
import 'screens/delete_account_screen.dart';
import 'screens/growth_screens.dart';
import 'screens/login_screen.dart';
import 'screens/order_screens.dart';
import 'screens/register_screen.dart';
import 'screens/shop_screens.dart';

/// Routes that need a signed-in customer. Browsing stays public.
const _protected = {
  '/account',
  '/account/addresses',
  '/account/notifications',
  '/account/points',
  '/account/referrals',
  '/account/offers',
  '/account/delete',
  '/wishlist',
  '/cart',
  '/checkout',
  '/orders',
};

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
      final guarded = _protected.contains(path) || path.startsWith('/orders/');
      if (!signedIn && guarded) return '/login?next=$path';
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
      GoRoute(path: '/account/recently-viewed', builder: (_, _) => const RecentlyViewedScreen()),
      GoRoute(
        path: '/account/notifications',
        builder: (_, _) => const NotificationSettingsScreen(),
      ),
      GoRoute(path: '/account/delete', builder: (_, _) => const DeleteAccountScreen()),
      GoRoute(path: '/account/points', builder: (_, _) => const PointsScreen()),
      GoRoute(path: '/account/referrals', builder: (_, _) => const ReferralsScreen()),
      GoRoute(path: '/account/offers', builder: (_, _) => const OffersScreen()),
      GoRoute(path: '/gift-card-balance', builder: (_, _) => const GiftCardBalanceScreen()),
      GoRoute(path: '/wishlist', builder: (_, _) => const WishlistScreen()),
      GoRoute(
        path: '/policies/:kind',
        builder: (_, state) => PolicyScreen(kind: state.pathParameters['kind']!),
      ),
      GoRoute(path: '/categories', builder: (_, _) => const CategoriesScreen()),
      GoRoute(path: '/compare', builder: (_, _) => const CompareScreen()),
      GoRoute(path: '/cart', builder: (_, _) => const CartScreen()),
      GoRoute(path: '/checkout', builder: (_, _) => const CheckoutScreen()),
      GoRoute(path: '/orders', builder: (_, _) => const OrdersScreen()),
      GoRoute(
        path: '/orders/:number',
        builder: (_, state) => OrderScreen(number: state.pathParameters['number']!),
      ),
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
