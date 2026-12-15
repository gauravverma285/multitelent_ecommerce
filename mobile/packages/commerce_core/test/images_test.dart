import 'package:commerce_core/commerce_core.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const set = '/m/a_w320.webp 320w, /m/a_w640.webp 640w, /m/a.jpg 1000w';

  test('picks the smallest copy that is wide enough', () {
    expect(pickFromSrcset(set, '/m/a.jpg', 200), '/m/a_w320.webp');
    expect(pickFromSrcset(set, '/m/a.jpg', 500), '/m/a_w640.webp');
    expect(pickFromSrcset(set, '/m/a.jpg', 2000), '/m/a.jpg');
  });

  test('falls back to the original without copies', () {
    expect(pickFromSrcset('', '/m/a.jpg', 300), '/m/a.jpg');
    expect(pickFromSrcset('garbage', '/m/a.jpg', 300), '/m/a.jpg');
  });

  test('product cards and product pages use the copies', () {
    final card = ProductCard.fromJson({
      'id': '1',
      'name': 'Lamp',
      'slug': 'lamp',
      'price_min': '10',
      'price_max': '10',
      'image_url': '/m/a.jpg',
      'image_srcset': set,
      'availability': 'in_stock',
    });
    expect(card.imageFor(400), '/m/a_w640.webp');
    final older = ProductCard.fromJson({
      'id': '1',
      'name': 'Lamp',
      'slug': 'lamp',
      'price_min': '10',
      'price_max': '10',
      'image_url': '/m/a.jpg',
      'availability': 'in_stock',
    });
    expect(older.imageFor(400), '/m/a.jpg');
  });
}
