import 'package:flutter/material.dart';

import '../models/models.dart';

final _hex = RegExp(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$');

/// Parses `#rgb` / `#rrggbb`; anything else yields [fallback].
Color parseHexColor(String? value, Color fallback) {
  if (value == null || !_hex.hasMatch(value)) return fallback;
  var hex = value.substring(1);
  if (hex.length == 3) hex = hex.split('').map((c) => '$c$c').join();
  return Color(int.parse('ff$hex', radix: 16));
}

/// Material 3 theme generated from the tenant's branding.
ThemeData buildTenantTheme(StoreBranding? branding, {Brightness brightness = Brightness.light}) {
  final primary = parseHexColor(branding?.primaryColor, const Color(0xFF111827));
  final secondary = parseHexColor(branding?.secondaryColor, const Color(0xFFF59E0B));
  final scheme = ColorScheme.fromSeed(
    seedColor: primary,
    brightness: brightness,
  ).copyWith(primary: primary, secondary: secondary);
  return ThemeData(
    colorScheme: scheme,
    useMaterial3: true,
    inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
  );
}
