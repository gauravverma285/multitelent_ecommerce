/// Push notifications (Phase 11), shared by the customer and seller apps.
///
/// Firebase is configured from `--dart-define` values (one Firebase project for the platform):
/// FIREBASE_API_KEY, FIREBASE_APP_ID, FIREBASE_SENDER_ID, FIREBASE_PROJECT_ID. Without them push is
/// skipped and the apps work as before. After sign-in the device token is registered with the
/// store's API; before sign-out it is removed, so the next person on the phone gets no pushes
/// meant for the previous one.
library;

import 'dart:async';

import 'package:dio/dio.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'providers.dart';
import 'ui/session_controller.dart';

class PushConfig {
  const PushConfig({
    required this.apiKey,
    required this.appId,
    required this.senderId,
    required this.projectId,
  });

  final String apiKey;
  final String appId;
  final String senderId;
  final String projectId;

  /// Null when the build carries no Firebase settings.
  static PushConfig? fromEnvironment() {
    const config = PushConfig(
      apiKey: String.fromEnvironment('FIREBASE_API_KEY'),
      appId: String.fromEnvironment('FIREBASE_APP_ID'),
      senderId: String.fromEnvironment('FIREBASE_SENDER_ID'),
      projectId: String.fromEnvironment('FIREBASE_PROJECT_ID'),
    );
    final complete = [
      config.apiKey,
      config.appId,
      config.senderId,
      config.projectId,
    ].every((v) => v.isNotEmpty);
    return complete ? config : null;
  }
}

/// A notification: what the server sent in `data` (e.g. type=order, number=ORD-0001).
class PushMessage {
  const PushMessage({this.title = '', this.body = '', this.data = const {}});

  final String title;
  final String body;
  final Map<String, String> data;
}

/// The device side of push. Firebase in the apps; a fake in tests.
abstract class PushMessaging {
  /// Asks the user (Android 13+, iOS). Returns whether notifications are allowed.
  Future<bool> requestPermission();

  Future<String?> token();

  Stream<String> get tokenRefreshes;

  /// Notifications the user tapped, including the one that launched the app.
  Stream<PushMessage> get opened;

  /// Notifications arriving while the app is open (the system does not show those).
  Stream<PushMessage> get foreground;
}

class FirebasePushMessaging implements PushMessaging {
  FirebasePushMessaging._();

  /// Initialises Firebase, or returns null when the build has no Firebase settings or setup fails.
  static Future<PushMessaging?> init(PushConfig? config) async {
    if (config == null || kIsWeb) return null;
    try {
      await Firebase.initializeApp(
        options: FirebaseOptions(
          apiKey: config.apiKey,
          appId: config.appId,
          messagingSenderId: config.senderId,
          projectId: config.projectId,
        ),
      );
      return FirebasePushMessaging._();
    } on Object catch (e) {
      debugPrint('Push disabled: Firebase could not start ($e)');
      return null;
    }
  }

  FirebaseMessaging get _m => FirebaseMessaging.instance;

  static PushMessage _message(RemoteMessage m) => PushMessage(
    title: m.notification?.title ?? '',
    body: m.notification?.body ?? '',
    data: {for (final e in m.data.entries) e.key: '${e.value}'},
  );

  @override
  Future<bool> requestPermission() async {
    final s = await _m.requestPermission();
    return s.authorizationStatus == AuthorizationStatus.authorized ||
        s.authorizationStatus == AuthorizationStatus.provisional;
  }

  // The server sends to registration tokens (FCM HTTP v1 `message.token`). Firebase's newer
  // installation-ID registration is opt-in and switches the token API off, so the apps keep
  // using tokens until the server moves to FID targets.
  @override
  // ignore: deprecated_member_use
  Future<String?> token() => _m.getToken();

  @override
  // ignore: deprecated_member_use
  Stream<String> get tokenRefreshes => _m.onTokenRefresh;

  @override
  Stream<PushMessage> get opened async* {
    final initial = await _m.getInitialMessage();
    if (initial != null) yield _message(initial);
    yield* FirebaseMessaging.onMessageOpenedApp.map(_message);
  }

  @override
  Stream<PushMessage> get foreground => FirebaseMessaging.onMessage.map(_message);
}

/// Overridden in each app's `main()` with [FirebasePushMessaging.init]; null = push off.
final pushMessagingProvider = Provider<PushMessaging?>((ref) => null);

/// What a person can switch on or off, per app.
const pushCategoryLabels = {
  AppRealm.customer: {
    'order_updates': ('Order updates', 'Confirmations and cancellations'),
    'delivery': ('Shipping and delivery', 'Shipped, out for delivery, delivered'),
    'returns': ('Returns and refunds', 'Return decisions and refunds'),
  },
  AppRealm.seller: {
    'seller_orders': ('New orders', 'Orders waiting for you to accept'),
    'payouts': ('Payouts', 'When the store records a payout'),
    'products': ('Product reviews', 'When a product is approved or rejected'),
    'email_seller_orders': ('Order emails', 'New and cancelled orders by email'),
    'email_payouts': ('Payout emails', 'Payouts by email'),
    'email_products': ('Product review emails', 'Approvals and rejections by email'),
  },
};

class PushRepository {
  PushRepository(this._client);

  final ApiClient _client;

  String _p(String path) =>
      _client.path(_client.realm == AppRealm.customer ? '/account$path' : path);

  Future<T> _guard<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> register(String token, String platform) => _guard(
    () => _client.dio.post<void>(_p('/devices'), data: {'token': token, 'platform': platform}),
  );

  Future<void> unregister(String token) =>
      _guard(() => _client.dio.post<void>(_p('/devices/unregister'), data: {'token': token}));

  Future<Map<String, bool>> preferences() => _guard(() async {
    final res = await _client.dio.get<Map<String, dynamic>>(_p('/notifications'));
    return res.data!.map((k, v) => MapEntry(k, v == true));
  });

  Future<Map<String, bool>> update(String key, bool value) => _guard(() async {
    final res = await _client.dio.patch<Map<String, dynamic>>(
      _p('/notifications'),
      data: {key: value},
    );
    return res.data!.map((k, v) => MapEntry(k, v == true));
  });
}

final pushRepositoryProvider = Provider<PushRepository>(
  (ref) => PushRepository(ref.watch(apiClientProvider)),
);

final notificationPreferencesProvider = FutureProvider<Map<String, bool>>(
  (ref) => ref.watch(pushRepositoryProvider).preferences(),
);

/// Whether the user allowed notifications on this device (null until asked).
class PushPermission extends Notifier<bool?> {
  @override
  bool? build() => null;

  void set(bool allowed) => state = allowed;
}

final pushPermissionProvider = NotifierProvider<PushPermission, bool?>(PushPermission.new);

/// Keeps this device's token registered for the signed-in person.
class PushRegistration {
  PushRegistration(this._ref);

  final Ref _ref;
  String? _token;
  StreamSubscription<String>? _refresh;

  String get _platform => defaultTargetPlatform == TargetPlatform.iOS ? 'ios' : 'android';

  Future<void> register() async {
    final messaging = _ref.read(pushMessagingProvider);
    if (messaging == null) return;
    try {
      final allowed = await messaging.requestPermission();
      _ref.read(pushPermissionProvider.notifier).set(allowed);
      if (!allowed) return;
      final token = await messaging.token();
      if (token != null) await _send(token);
      _refresh ??= messaging.tokenRefreshes.listen(_send);
    } on Object catch (e) {
      debugPrint('Push registration failed: $e');
    }
  }

  Future<void> _send(String token) async {
    try {
      await _ref.read(pushRepositoryProvider).register(token, _platform);
      _token = token;
    } on ApiException catch (e) {
      debugPrint('Push token not registered: ${e.message}');
    }
  }

  /// Called before sign-out, while the session is still valid.
  Future<void> unregister() async {
    await _refresh?.cancel();
    _refresh = null;
    final token = _token;
    _token = null;
    if (token == null) return;
    try {
      await _ref.read(pushRepositoryProvider).unregister(token);
    } on ApiException {
      // Offline: the server drops the token when FCM reports it, or when someone else signs in.
    }
  }
}

final pushRegistrationProvider = Provider<PushRegistration>(PushRegistration.new);

/// Registers after sign-in, and hands tapped / foreground notifications to the app.
class PushBinder extends ConsumerStatefulWidget {
  const PushBinder({super.key, required this.child, required this.onOpen, this.messengerKey});

  final Widget child;

  /// Open what the notification is about (e.g. the order).
  final void Function(Map<String, String> data) onOpen;

  /// Shows notifications that arrive while the app is open.
  final GlobalKey<ScaffoldMessengerState>? messengerKey;

  @override
  ConsumerState<PushBinder> createState() => _PushBinderState();
}

class _PushBinderState extends ConsumerState<PushBinder> {
  final _subs = <StreamSubscription<PushMessage>>[];

  @override
  void initState() {
    super.initState();
    final messaging = ref.read(pushMessagingProvider);
    if (messaging == null) return;
    _subs
      ..add(messaging.opened.listen((m) => widget.onOpen(m.data)))
      ..add(messaging.foreground.listen(_show));
    if (ref.read(sessionProvider).value != null) {
      unawaited(ref.read(pushRegistrationProvider).register());
    }
  }

  void _show(PushMessage m) {
    final text = [m.title, m.body].where((t) => t.isNotEmpty).join(': ');
    if (text.isEmpty) return;
    widget.messengerKey?.currentState?.showSnackBar(
      SnackBar(
        content: Text(text),
        action: SnackBarAction(label: 'View', onPressed: () => widget.onOpen(m.data)),
      ),
    );
  }

  @override
  void dispose() {
    for (final s in _subs) {
      unawaited(s.cancel());
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(sessionProvider, (previous, next) {
      final before = previous?.value?.id;
      final now = next.value?.id;
      if (now != null && now != before) {
        unawaited(ref.read(pushRegistrationProvider).register());
      }
    });
    return widget.child;
  }
}

/// Switches for each kind of notification.
class NotificationSettingsScreen extends ConsumerWidget {
  const NotificationSettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final realm = ref.watch(appRealmProvider);
    final labels = pushCategoryLabels[realm]!;
    final enabled = ref.watch(pushMessagingProvider) != null;
    final allowed = ref.watch(pushPermissionProvider);
    final prefs = ref.watch(notificationPreferencesProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Notifications')),
      body: ListView(
        children: [
          if (!enabled)
            const ListTile(
              key: Key('push-unavailable'),
              leading: Icon(Icons.notifications_off_outlined),
              title: Text('Notifications are not set up for this app yet.'),
              subtitle: Text('Your choices below are saved for when they are.'),
            )
          else if (allowed == false)
            const ListTile(
              key: Key('push-blocked'),
              leading: Icon(Icons.notifications_off_outlined),
              title: Text('Notifications are turned off for this app.'),
              subtitle: Text('Allow them in your phone settings to receive updates.'),
            ),
          ...prefs.when(
            loading: () => const [LinearProgressIndicator()],
            error: (e, _) => [ListTile(title: Text('Could not load: $e'))],
            data: (values) => [
              for (final MapEntry(key: key, value: (title, subtitle)) in labels.entries)
                SwitchListTile(
                  key: Key('pref-$key'),
                  title: Text(title),
                  subtitle: Text(subtitle),
                  value: values[key] ?? true,
                  onChanged: (v) async {
                    try {
                      await ref.read(pushRepositoryProvider).update(key, v);
                    } on ApiException catch (e) {
                      if (context.mounted) {
                        ScaffoldMessenger.of(context)
                            .showSnackBar(SnackBar(content: Text(e.message)));
                      }
                    }
                    ref.invalidate(notificationPreferencesProvider);
                  },
                ),
            ],
          ),
        ],
      ),
    );
  }
}
