import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app.dart';

/// Run with: flutter run --dart-define-from-file=tenants/demo.json
void main() {
  runApp(
    ProviderScope(
      overrides: [
        tenantConfigProvider.overrideWithValue(TenantConfig.fromEnvironment()),
        appRealmProvider.overrideWithValue(AppRealm.customer),
      ],
      child: const CustomerApp(),
    ),
  );
}
