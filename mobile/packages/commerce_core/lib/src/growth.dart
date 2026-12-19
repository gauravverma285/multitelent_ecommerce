/// Phase 14 in the customer app: loyalty points, referrals, offer choices, WhatsApp order updates
/// and the gift card balance check. Each screen is shown only when the store runs the module, so
/// the app keeps working against servers where these modules are off.
library;

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_exception.dart';
import 'providers.dart';

const loyaltyModule = 'loyalty';
const referralsModule = 'referrals';
const giftCardsModule = 'gift_cards';
const campaignsModule = 'campaigns';
const whatsappModule = 'whatsapp';

String _s(Object? v) => v is String ? v : (v?.toString() ?? '');
DateTime? _date(Object? v) => v is String && v.isNotEmpty ? DateTime.tryParse(v) : null;

/// "Use 250 points (₹250.00 off)", as on the website.
String pointsChoiceLabel(int points, String off) =>
    'Use $points point${points == 1 ? '' : 's'} ($off off)';

/// "+60" or "-25".
String signedPoints(int points) => points > 0 ? '+$points' : '$points';

class PointsEntry {
  const PointsEntry({
    required this.id,
    required this.label,
    required this.points,
    required this.status,
    required this.statusLabel,
    required this.createdAt,
    this.orderNumber = '',
  });

  factory PointsEntry.fromJson(Map<String, dynamic> j) {
    final note = _s(j['note']);
    return PointsEntry(
      id: j['id'] as String,
      label: note.isNotEmpty ? note : _s(j['kind_label']),
      points: j['points'] as int,
      status: _s(j['status']),
      statusLabel: _s(j['status_label']),
      orderNumber: _s(j['order_number']),
      createdAt: _date(j['created_at']) ?? DateTime.fromMillisecondsSinceEpoch(0),
    );
  }

  final String id;

  /// The staff note, or what kind of entry it is ("Order", "Bonus", ...).
  final String label;
  final int points;
  final String status;
  final String statusLabel;
  final String orderNumber;
  final DateTime createdAt;
}

class Loyalty {
  const Loyalty({
    required this.enabled,
    this.pointsPer100 = '',
    this.signedIn = false,
    this.balance = 0,
    this.pending = 0,
    this.value = '0.00',
    this.nextExpiryPoints = 0,
    this.nextExpiryAt,
    this.entries = const [],
  });

  factory Loyalty.fromJson(Map<String, dynamic> j) {
    final program = j['program'] as Map?;
    final account = j['account'] as Map?;
    return Loyalty(
      enabled: j['enabled'] == true && program != null,
      pointsPer100: _s(program?['points_per_100']).replaceFirst(RegExp(r'\.0+$'), ''),
      signedIn: account != null,
      balance: account?['balance'] as int? ?? 0,
      pending: account?['pending'] as int? ?? 0,
      value: _s(account?['value'] ?? '0.00'),
      nextExpiryPoints: account?['next_expiry_points'] as int? ?? 0,
      nextExpiryAt: _date(account?['next_expiry_at']),
      entries: [
        for (final e in (j['entries'] as List?) ?? const [])
          PointsEntry.fromJson((e as Map).cast<String, dynamic>()),
      ],
    );
  }

  final bool enabled;
  final String pointsPer100;
  final bool signedIn;
  final int balance;
  final int pending;

  /// What the balance is worth now.
  final String value;
  final int nextExpiryPoints;
  final DateTime? nextExpiryAt;
  final List<PointsEntry> entries;
}

class Referral {
  const Referral({
    required this.friend,
    required this.statusLabel,
    required this.reward,
    required this.createdAt,
  });

  final String friend;
  final String statusLabel;
  final String reward;
  final DateTime createdAt;
}

class Referrals {
  const Referrals({
    required this.enabled,
    this.friendOffer = '',
    this.referrerOffer = '',
    this.code = '',
    this.linkPath = '',
    this.rewarded = 0,
    this.referrals = const [],
  });

  factory Referrals.fromJson(Map<String, dynamic> j) {
    final a = j['account'] as Map?;
    return Referrals(
      enabled: j['enabled'] == true,
      friendOffer: _s(j['friend_offer']),
      referrerOffer: _s(j['referrer_offer']),
      code: _s(a?['code']),
      linkPath: _s(a?['link_path']),
      rewarded: a?['rewarded'] as int? ?? 0,
      referrals: [
        for (final r in (a?['referrals'] as List?) ?? const [])
          Referral(
            friend: _s((r as Map)['friend']),
            statusLabel: _s(r['status_label']),
            reward: _s(r['reward']),
            createdAt: _date(r['created_at']) ?? DateTime.fromMillisecondsSinceEpoch(0),
          ),
      ],
    );
  }

  final bool enabled;
  final String friendOffer;
  final String referrerOffer;

  /// Empty when not signed in.
  final String code;
  final String linkPath;
  final int rewarded;
  final List<Referral> referrals;

  /// The invitation to share, as on the website.
  String shareText(String link, String store) => friendOffer.isNotEmpty
      ? 'Join me at $store: you get $friendOffer. $link'
      : 'Join me at $store: $link';
}

/// Offers by email and on WhatsApp (separate from order updates).
class MarketingChoices {
  const MarketingChoices({
    required this.available,
    required this.email,
    required this.emailAddress,
    required this.whatsappOffered,
    required this.whatsapp,
    required this.whatsappNumber,
  });

  factory MarketingChoices.fromJson(Map<String, dynamic> j) => MarketingChoices(
    available: j['available'] == true,
    email: j['email'] == true,
    emailAddress: _s(j['email_address']),
    whatsappOffered: j['whatsapp_offered'] == true,
    whatsapp: j['whatsapp'] == true,
    whatsappNumber: _s(j['whatsapp_number']),
  );

  /// The store sends offers.
  final bool available;
  final bool email;
  final String emailAddress;
  final bool whatsappOffered;
  final bool whatsapp;
  final String whatsappNumber;
}

/// Order updates on WhatsApp (Phase 13).
class WhatsAppUpdates {
  const WhatsAppUpdates({required this.offered, required this.optedIn, required this.phone});

  factory WhatsAppUpdates.fromJson(Map<String, dynamic> j) => WhatsAppUpdates(
    offered: j['offered'] == true,
    optedIn: j['opted_in'] == true,
    phone: _s(j['phone']),
  );

  final bool offered;
  final bool optedIn;
  final String phone;
}

class GiftCardBalance {
  const GiftCardBalance({
    required this.last4,
    required this.balance,
    required this.currency,
    required this.expiresOn,
    required this.problem,
  });

  factory GiftCardBalance.fromJson(Map<String, dynamic> j) => GiftCardBalance(
    last4: _s(j['last4']),
    balance: _s(j['balance']),
    currency: _s(j['currency']),
    expiresOn: _date(j['expires_on']),
    problem: _s(j['problem']),
  );

  final String last4;
  final String balance;
  final String currency;
  final DateTime? expiresOn;

  /// Why the card cannot be used now; empty if it can.
  final String problem;
}

class GrowthRepository {
  GrowthRepository(this._ref);

  final Ref _ref;
  Dio get _dio => _ref.read(apiClientProvider).dio;
  static const _p = '/api/v1/store';

  Future<T> _guard<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> _get(String path) =>
      _guard(() async => (await _dio.get<Map<String, dynamic>>('$_p$path')).data!);

  Future<Map<String, dynamic>> _patch(String path, Map<String, dynamic> body) =>
      _guard(() async => (await _dio.patch<Map<String, dynamic>>('$_p$path', data: body)).data!);

  Future<Loyalty> loyalty() async => Loyalty.fromJson(await _get('/loyalty'));

  Future<Referrals> referrals() async => Referrals.fromJson(await _get('/referrals'));

  Future<MarketingChoices> marketing() async =>
      MarketingChoices.fromJson(await _get('/account/marketing'));

  Future<MarketingChoices> setMarketing({
    bool? email,
    bool? whatsapp,
    String? whatsappNumber,
  }) async => MarketingChoices.fromJson(
    await _patch('/account/marketing', {
      'email': ?email,
      'whatsapp': ?whatsapp,
      'whatsapp_number': ?whatsappNumber,
    }),
  );

  Future<WhatsAppUpdates> whatsappUpdates() async =>
      WhatsAppUpdates.fromJson(await _get('/account/whatsapp'));

  Future<WhatsAppUpdates> setWhatsappUpdates({required bool optedIn, String? phone}) async =>
      WhatsAppUpdates.fromJson(
        await _patch('/account/whatsapp', {'opted_in': optedIn, 'phone': ?phone}),
      );

  /// Limited by the server to 10 checks an hour per IP address.
  Future<GiftCardBalance> giftCardBalance(String code) => _guard(() async {
    final res = await _dio.post<Map<String, dynamic>>(
      '$_p/gift-cards/balance',
      data: {'code': code},
    );
    return GiftCardBalance.fromJson(res.data!);
  });
}

final growthRepositoryProvider = Provider<GrowthRepository>(GrowthRepository.new);
final loyaltyProvider = FutureProvider<Loyalty>(
  (ref) => ref.watch(growthRepositoryProvider).loyalty(),
);
final referralsProvider = FutureProvider<Referrals>(
  (ref) => ref.watch(growthRepositoryProvider).referrals(),
);
final marketingChoicesProvider = FutureProvider<MarketingChoices>(
  (ref) => ref.watch(growthRepositoryProvider).marketing(),
);
final whatsappUpdatesProvider = FutureProvider<WhatsAppUpdates>(
  (ref) => ref.watch(growthRepositoryProvider).whatsappUpdates(),
);
