/// Plain data models mirroring the backend OpenAPI schemas
/// (see web/packages/api-client/openapi/store.yaml).
class AppUser {
  const AppUser({
    required this.id,
    required this.email,
    required this.firstName,
    required this.lastName,
    required this.principalType,
    required this.emailVerified,
  });

  factory AppUser.fromJson(Map<String, dynamic> json) => AppUser(
    id: json['id'] as String,
    email: json['email'] as String,
    firstName: json['first_name'] as String? ?? '',
    lastName: json['last_name'] as String? ?? '',
    principalType: json['principal_type'] as String,
    emailVerified: json['email_verified'] as bool? ?? false,
  );

  final String id;
  final String email;
  final String firstName;
  final String lastName;
  final String principalType;
  final bool emailVerified;

  String get displayName {
    final name = '$firstName $lastName'.trim();
    return name.isEmpty ? email : name;
  }
}

class StoreBranding {
  const StoreBranding({
    required this.storeName,
    required this.primaryColor,
    required this.secondaryColor,
    this.logoUrl,
  });

  factory StoreBranding.fromJson(Map<String, dynamic> json) => StoreBranding(
    storeName: json['store_name'] as String,
    primaryColor: json['primary_color'] as String? ?? '#111827',
    secondaryColor: json['secondary_color'] as String? ?? '#f59e0b',
    logoUrl: json['logo_url'] as String?,
  );

  final String storeName;
  final String primaryColor;
  final String secondaryColor;
  final String? logoUrl;
}

class StoreBootstrap {
  const StoreBootstrap({
    required this.tenantId,
    required this.slug,
    required this.name,
    required this.currency,
    required this.locale,
    required this.branding,
    required this.modules,
    this.policies = const [],
  });

  factory StoreBootstrap.fromJson(Map<String, dynamic> json) {
    final tenant = json['tenant'] as Map<String, dynamic>;
    return StoreBootstrap(
      tenantId: tenant['id'] as String,
      slug: tenant['slug'] as String,
      name: tenant['name'] as String,
      currency: tenant['currency'] as String,
      locale: tenant['locale'] as String,
      branding: StoreBranding.fromJson(json['branding'] as Map<String, dynamic>),
      modules: (json['modules'] as List).cast<String>().toSet(),
      policies: [
        for (final p in (json['policies'] as List?) ?? const [])
          PolicyLink.fromJson(p as Map<String, dynamic>),
      ],
    );
  }

  final String tenantId;
  final String slug;
  final String name;
  final String currency;
  final String locale;
  final StoreBranding branding;
  final Set<String> modules;

  /// Published store policies (terms, privacy, refund, shipping), in display order.
  final List<PolicyLink> policies;

  bool hasModule(String code) => modules.contains(code);
}

class PolicyLink {
  const PolicyLink({required this.kind, required this.title});

  factory PolicyLink.fromJson(Map<String, dynamic> json) =>
      PolicyLink(kind: json['kind'] as String, title: json['title'] as String);

  final String kind;
  final String title;
}
