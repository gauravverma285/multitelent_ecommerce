import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'router.dart';

class CustomerApp extends ConsumerWidget {
  const CustomerApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return TenantBootstrapGate(
      builder: (context, bootstrap, theme) => MaterialApp.router(
        title: bootstrap.branding.storeName,
        theme: theme,
        debugShowCheckedModeBanner: false,
        routerConfig: ref.watch(routerProvider),
      ),
    );
  }
}
