import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'router.dart';

final _messenger = GlobalKey<ScaffoldMessengerState>();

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
        scaffoldMessengerKey: _messenger,
        builder: (context, child) => PushBinder(
          messengerKey: _messenger,
          onOpen: (data) {
            final number = data['number'];
            if (data['type'] == 'order' && number != null && number.isNotEmpty) {
              ref.read(routerProvider).push('/orders/${Uri.encodeComponent(number)}');
            }
          },
          child: child ?? const SizedBox.shrink(),
        ),
      ),
    );
  }
}
