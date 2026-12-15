import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app.dart';

/// Run with: flutter run --dart-define-from-file=tenants/demo.json
/// Push notifications also need the FIREBASE_* values (see docs); without them push is off.
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final push = await FirebasePushMessaging.init(PushConfig.fromEnvironment());
  runApp(
    ProviderScope(
      overrides: [
        tenantConfigProvider.overrideWithValue(TenantConfig.fromEnvironment()),
        appRealmProvider.overrideWithValue(AppRealm.customer),
        pushMessagingProvider.overrideWithValue(push),
      ],
      child: const CustomerApp(),
    ),
  );
}
