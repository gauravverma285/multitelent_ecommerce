import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:seller_app/screens/couriers_screen.dart';
import 'package:seller_app/screens/orders_screen.dart';
import 'package:seller_app/seller_api.dart';

/// Phase 13 step 7: courier accounts and courier booking in the seller app, against a fake API
/// (no courier is called).

Map<String, dynamic> _field(
  String name,
  String label, {
  bool secret = false,
  bool required = true,
  String kind = 'text',
  List<List<String>> choices = const [],
}) => {
  'name': name,
  'label': label,
  'secret': secret,
  'required': required,
  'help': '',
  'kind': kind,
  'choices': choices,
  'max_length': 200,
};

final _shiprocket = CourierProvider.fromJson({
  'code': 'shiprocket',
  'name': 'Shiprocket',
  'kind': 'courier',
  'description': 'Ship with your Shiprocket account.',
  'modes': ['live'],
  'credentials': [
    _field('email', 'API user email', kind: 'email'),
    _field('password', 'API user password', secret: true),
  ],
  'settings': [
    _field('pickup_location', 'Pickup location'),
    _field('default_weight_g', 'Default weight (g)', required: false, kind: 'number'),
    _field(
      'courier_choice',
      'Courier choice',
      required: false,
      kind: 'choice',
      choices: [
        ['cheapest', 'Cheapest'],
        ['fastest', 'Fastest'],
      ],
    ),
  ],
  'setup_notes': ['Create an API user in Shiprocket.'],
});

Map<String, dynamic> _account({String status = 'draft', bool? ok, String label = 'Shiprocket'}) => {
  'id': 'acc1',
  'provider': 'shiprocket',
  'provider_name': 'Shiprocket',
  'kind': 'courier',
  'mode': 'live',
  'label': label,
  'status': status,
  'credentials': [
    {'name': 'email', 'secret': false, 'set': true, 'value': 'api@example.com'},
    {'name': 'password', 'secret': true, 'set': true, 'value': ''},
  ],
  'credentials_unreadable': false,
  'settings': {'pickup_location': 'Craft House', 'default_weight_g': 500},
  'last_check_ok': ok,
  'last_check_message': ok == null ? '' : (ok ? 'Signed in.' : 'Wrong password.'),
};

Map<String, dynamic> _order(String status, {Map<String, dynamic>? tracking}) => {
  'id': 'so1',
  'number': 'A1001-V1',
  'status': status,
  'subtotal': '1000.00',
  'commission_total': '100.00',
  'earning_total': '900.00',
  'payment_method': 'cod',
  'created_at': '2026-12-17T10:00:00Z',
  'lines': [
    {
      'product_name': 'Vase',
      'variant_label': '',
      'sku': 'VAS-S',
      'quantity': 1,
      'line_total': '1000.00',
    },
  ],
  'shipping_address': {'full_name': 'Asha Rao', 'line1': '12 MG Road', 'city': 'Bengaluru'},
  'tracking': tracking,
};

const _booked = {
  'carrier': 'Amazon Surface',
  'number': '321055706540',
  'url': '',
  'status': 'pending_pickup',
  'status_label': 'Awaiting pickup',
  'is_courier': true,
  'pickup_scheduled_for': '2026-12-18T10:00:00Z',
  'cod_amount': '1000.00',
  'events': [
    {'at': '2026-12-17T12:00:00Z', 'location': 'Mysuru', 'text': 'Pickup scheduled'},
  ],
};

class FakeApi implements SellerApi {
  final calls = <String>[];
  final bodies = <String, Object?>{};
  List<CourierAccount> accounts = [];
  List<CourierOption> options = [];
  String orderStatus = 'packed';
  Map<String, dynamic>? tracking;

  @override
  Future<List<CourierProvider>> courierProviders() async => [_shiprocket];

  @override
  Future<List<CourierAccount>> courierAccounts() async => accounts;

  @override
  Future<CourierAccount> saveCourierAccount({
    String? id,
    required String provider,
    required String label,
    required String mode,
    required Map<String, String> credentials,
    required Map<String, dynamic> settings,
  }) async {
    calls.add('save');
    bodies['save'] = {
      'id': id,
      'label': label,
      'mode': mode,
      'credentials': credentials,
      'settings': settings,
    };
    return CourierAccount.fromJson(_account(label: label));
  }

  @override
  Future<CourierAccount> testCourierAccount(String id) async {
    calls.add('test');
    return CourierAccount.fromJson(_account(ok: true));
  }

  @override
  Future<CourierAccount> enableCourierAccount(String id, bool enabled) async {
    calls.add(enabled ? 'enable' : 'disable');
    return CourierAccount.fromJson(_account(status: enabled ? 'active' : 'disabled', ok: true));
  }

  @override
  Future<SellerOrder> order(String id) async =>
      SellerOrder.fromJson(_order(orderStatus, tracking: tracking));

  @override
  Future<List<CourierOption>> courierOptions() async => options;

  @override
  Future<CourierQuote> courierRates(String orderId, Map<String, dynamic> parcel) async {
    calls.add('rates');
    bodies['rates'] = parcel;
    return CourierQuote.fromJson({
      'rates': [
        {'code': '43', 'name': 'Amazon Surface', 'charge': '54.00', 'estimated_days': 4},
        {'code': '19', 'name': 'Express', 'charge': '90.00', 'estimated_days': 1},
      ],
      'parcel': {'weight_g': 900, 'length_cm': 20, 'width_cm': 15, 'height_cm': 10},
      'cod_amount': '1000.00',
      'value': '1000.00',
    });
  }

  @override
  Future<SellerOrder> act(String id, String action, [Map<String, dynamic>? body]) async {
    calls.add(action);
    bodies[action] = body;
    if (action == 'courier') {
      orderStatus = 'dispatched';
      tracking = _booked;
    } else if (action == 'courier-cancel') {
      orderStatus = 'packed';
      tracking = null;
    }
    return SellerOrder.fromJson(_order(orderStatus, tracking: tracking));
  }

  @override
  Future<String> courierLabel(String orderId) async {
    calls.add('label');
    return 'https://labels.example.com/321055706540.pdf';
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _wrap(Widget child, FakeApi api, {List<String>? opened}) => ProviderScope(
  overrides: [
    sellerApiProvider.overrideWithValue(api),
    openLabelProvider.overrideWithValue((url) async {
      opened?.add(url);
      return true;
    }),
  ],
  child: MaterialApp(home: child),
);

void _tall(WidgetTester tester) {
  tester.view.physicalSize = const Size(1080, 3600);
  tester.view.devicePixelRatio = 1.5;
  addTearDown(tester.view.reset);
}

void main() {
  testWidgets('connect an account: fields from the registry, test, then enable', (tester) async {
    _tall(tester);
    final api = FakeApi();
    await tester.pumpWidget(_wrap(const CourierAccountsScreen(), api));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('courier-none')), findsOneWidget);

    await tester.tap(find.byKey(const Key('courier-connect-shiprocket')));
    await tester.pumpAndSettle();
    expect(find.text('Connect Shiprocket'), findsOneWidget);
    expect(find.text('• Create an API user in Shiprocket.'), findsOneWidget);

    await tester.tap(find.byKey(const Key('courier-save')));
    await tester.pump();
    expect(find.text('This field is required.'), findsNWidgets(3));
    expect(api.calls, isEmpty);

    await tester.enterText(find.byKey(const Key('courier-credential-email')), 'api@example.com');
    await tester.enterText(find.byKey(const Key('courier-credential-password')), 'secret-1');
    await tester.enterText(find.byKey(const Key('courier-setting-pickup_location')), 'Craft House');
    await tester.enterText(find.byKey(const Key('courier-setting-default_weight_g')), '500');
    await tester.tap(find.byKey(const Key('courier-save')));
    await tester.pumpAndSettle();
    expect(api.bodies['save'], {
      'id': null,
      'label': 'Shiprocket',
      'mode': 'live',
      'credentials': {'email': 'api@example.com', 'password': 'secret-1'},
      'settings': {'pickup_location': 'Craft House', 'default_weight_g': 500, 'courier_choice': ''},
    });
    // The password is cleared once saved, and the account cannot be used before a test passes.
    expect(
      tester
          .widget<TextField>(
            find.descendant(
              of: find.byKey(const Key('courier-credential-password')),
              matching: find.byType(TextField),
            ),
          )
          .controller!
          .text,
      '',
    );
    expect(find.text('Saved. Leave empty to keep it.'), findsOneWidget);
    expect(
      tester.widget<OutlinedButton>(find.byKey(const Key('courier-enable'))).onPressed,
      isNull,
    );

    await tester.tap(find.byKey(const Key('courier-test')));
    await tester.pumpAndSettle();
    expect(find.text('Test passed: Signed in.'), findsOneWidget);
    await tester.tap(find.byKey(const Key('courier-enable')));
    await tester.pumpAndSettle();
    expect(api.calls, ['save', 'test', 'enable']);
    expect(find.byKey(const Key('courier-disable')), findsOneWidget);
  });

  test('a saved account sends only what changed and never an empty secret', () {
    final saved = CourierAccount.fromJson(_account(status: 'active', ok: true));
    final values = courierFormValues(_shiprocket, saved);
    expect(values.credentials, {'email': 'api@example.com', 'password': ''});
    expect(values.settings, {
      'pickup_location': 'Craft House',
      'default_weight_g': '500',
      'courier_choice': '',
    });
    final unchanged = courierChanges(_shiprocket, values.credentials, values.settings, saved);
    expect(unchanged.credentials, isEmpty);
    expect(unchanged.settings, isEmpty);
    final changed = courierChanges(
      _shiprocket,
      {...values.credentials, 'password': 'new-secret'},
      {...values.settings, 'default_weight_g': '', 'courier_choice': 'fastest'},
      saved,
    );
    expect(changed.credentials, {'password': 'new-secret'});
    expect(changed.settings, {'default_weight_g': '', 'courier_choice': 'fastest'});
  });

  testWidgets('dispatch by courier: rates, book, label and cancel before pickup', (tester) async {
    _tall(tester);
    final api = FakeApi()
      ..options = [
        CourierOption.fromJson({
          'account': 'acc1',
          'label': 'My Shiprocket',
          'provider': 'shiprocket',
          'ready': true,
          'note': '',
        }),
      ];
    final opened = <String>[];
    await tester.pumpWidget(_wrap(const OrderDetailScreen(id: 'so1'), api, opened: opened));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('order-dispatch')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('dispatch-courier')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('book-weight')), '900');
    await tester.tap(find.byKey(const Key('book-rates')));
    await tester.pumpAndSettle();
    expect(api.bodies['rates'], {'account': 'acc1', 'weight_g': 900});
    expect(find.text('900 g · courier collects ₹1,000.00'), findsOneWidget);
    expect(find.text('4 days'), findsOneWidget);

    await tester.tap(find.byKey(const Key('book-rate-19')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('book-confirm')));
    await tester.pumpAndSettle();
    expect(api.bodies['courier'], {
      'account': 'acc1',
      'weight_g': 900,
      'pickup': true,
      'courier_code': '19',
      'charge': '90.00',
    });
    expect(find.text('DISPATCHED'), findsOneWidget);
    expect(find.text('Amazon Surface 321055706540'), findsOneWidget);
    expect(
      find.textContaining('Shipment awaiting pickup · courier collects ₹1,000.00'),
      findsOneWidget,
    );
    expect(find.textContaining('Pickup scheduled (Mysuru)'), findsOneWidget);

    await tester.tap(find.byKey(const Key('order-courier-label')));
    await tester.pumpAndSettle();
    expect(opened, ['https://labels.example.com/321055706540.pdf']);

    await tester.tap(find.byKey(const Key('order-courier-cancel')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel booking').last);
    await tester.pumpAndSettle();
    expect(api.calls, ['rates', 'courier', 'label', 'courier-cancel']);
    expect(find.text('PACKED'), findsOneWidget);
    expect(find.byKey(const Key('order-tracking')), findsNothing);
  });

  testWidgets('the store account cannot be used before the store sets the pickup', (tester) async {
    _tall(tester);
    final api = FakeApi()
      ..options = [
        CourierOption.fromJson({
          'account': 'store',
          'label': 'Store account (Shiprocket)',
          'provider': 'shiprocket',
          'ready': false,
          'note': 'The store has not set your pickup location in its courier account yet.',
        }),
      ];
    await tester.pumpWidget(_wrap(const OrderDetailScreen(id: 'so1'), api));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('order-dispatch')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('dispatch-courier')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('book-not-ready')), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const Key('book-confirm'))).onPressed, isNull);
    expect(tester.widget<OutlinedButton>(find.byKey(const Key('book-rates'))).onPressed, isNull);
  });

  testWidgets('without courier accounts, dispatch asks for tracking by hand', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(_wrap(const OrderDetailScreen(id: 'so1'), api));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('order-dispatch')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('dispatch-courier')), findsNothing);
    expect(find.byKey(const Key('dispatch-tracking')), findsOneWidget);
  });
}
