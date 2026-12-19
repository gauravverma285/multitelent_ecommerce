import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'compare_screen.dart';
import 'sections.dart';

/// Product card used by every product list.
class ProductTile extends ConsumerWidget {
  const ProductTile({super.key, required this.product});

  final ProductCard product;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final currency = ref.watch(storeBootstrapProvider).value?.currency ?? 'INR';
    final p = product;
    final price = formatPrice(p.priceMin, currency);
    final out = p.availability == Availability.outOfStock;
    return InkWell(
      onTap: () => context.push('/p/${p.slug}'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          AspectRatio(
            aspectRatio: 1,
            child: Stack(
              fit: StackFit.expand,
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: p.imageUrl == null
                      ? ColoredBox(
                          color: Colors.grey.shade200,
                          child: Center(child: Text(p.name.isEmpty ? '' : p.name[0])),
                        )
                      : Image.network(
                          // Grid cards are about half the screen wide.
                          _absolute(
                            ref,
                            p.imageFor(
                              (MediaQuery.sizeOf(context).width /
                                      2 *
                                      MediaQuery.devicePixelRatioOf(context))
                                  .round(),
                            )!,
                          ),
                          fit: BoxFit.cover,
                          errorBuilder: (_, _, _) => ColoredBox(color: Colors.grey.shade200),
                        ),
                ),
                if (out)
                  const Positioned(
                    left: 6,
                    top: 6,
                    child: Chip(label: Text('Out of stock'), visualDensity: VisualDensity.compact),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 6),
          Text(
            p.name,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.titleSmall,
          ),
          Text(p.priceMax != null && p.priceMax != p.priceMin ? 'From $price' : price),
          CompareChip(productId: p.id, name: p.name),
        ],
      ),
    );
  }
}

/// Media URLs may be relative (/media/...): resolve against the API origin.
String _absolute(WidgetRef ref, String url) {
  if (url.startsWith('http')) return url;
  final base = ref.read(tenantConfigProvider).apiBaseUrl;
  return base.resolve(url).toString();
}

String absoluteMediaUrl(WidgetRef ref, String url) => _absolute(ref, url);

class ProductGrid extends StatelessWidget {
  const ProductGrid({super.key, required this.products, this.shrinkWrap = false});

  final List<ProductCard> products;
  final bool shrinkWrap;

  @override
  Widget build(BuildContext context) {
    if (products.isEmpty) {
      return const Padding(
        padding: EdgeInsets.all(24),
        child: Center(child: Text('No products found.')),
      );
    }
    return GridView.builder(
      shrinkWrap: shrinkWrap,
      physics: shrinkWrap ? const NeverScrollableScrollPhysics() : null,
      padding: const EdgeInsets.all(12),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 220,
        childAspectRatio: 0.62,
        crossAxisSpacing: 12,
        mainAxisSpacing: 12,
      ),
      itemCount: products.length,
      itemBuilder: (_, i) => ProductTile(product: products[i]),
    );
  }
}

/// "Recently viewed" products in a horizontal strip (product pages and the cart); hidden when
/// there is nothing to show.
class RecentlyViewedStrip extends ConsumerWidget {
  const RecentlyViewedStrip({super.key, this.exclude});

  final String? exclude;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = (ref.watch(recentlyViewedProvider).value ?? const <ProductCard>[])
        .where((p) => p.id != exclude)
        .take(10)
        .toList();
    if (items.isEmpty) return const SizedBox.shrink();
    return Column(
      key: const Key('recently-viewed'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SizedBox(height: 24),
        Text('Recently viewed', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 10),
        SizedBox(
          height: 260,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: items.length,
            separatorBuilder: (_, _) => const SizedBox(width: 12),
            itemBuilder: (_, i) => SizedBox(width: 150, child: ProductTile(product: items[i])),
          ),
        ),
      ],
    );
  }
}

/// Native rendering of a published builder section. Unknown types are skipped safely.
class SectionWidget extends ConsumerWidget {
  const SectionWidget({super.key, required this.section});

  final PageSection section;

  static const supported = {
    'announcement_bar',
    'hero_banner',
    'rich_text',
    'promotional_banner',
    'featured_products',
    'new_arrivals',
    'product_carousel',
    'category_grid',
    'best_sellers',
    'image_slider',
    'video',
    'testimonials',
    'brand_logos',
    'newsletter',
    'columns',
    'bento_grid',
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = section;
    final text = Theme.of(context).textTheme;
    switch (s.type) {
      case 'image_slider':
        return ImageSliderSection(section: s);
      case 'video':
        return VideoSection(section: s);
      case 'testimonials':
        return TestimonialsSection(section: s);
      case 'brand_logos':
        return BrandLogosSection(section: s);
      case 'newsletter':
        return NewsletterSection(section: s);
      case 'columns':
        return ColumnsSection(section: s);
      case 'bento_grid':
        return BentoGridSection(section: s);
      case 'announcement_bar':
        return Container(
          color: Theme.of(context).colorScheme.primary,
          padding: const EdgeInsets.all(10),
          child: Text(
            s.text('text'),
            textAlign: TextAlign.center,
            style: TextStyle(color: Theme.of(context).colorScheme.onPrimary),
          ),
        );
      case 'hero_banner':
      case 'promotional_banner':
        final image = s.text('image');
        return Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (image.isNotEmpty)
                ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Image.network(
                    absoluteMediaUrl(ref, image),
                    height: 180,
                    width: double.infinity,
                    fit: BoxFit.cover,
                    errorBuilder: (_, _, _) => const SizedBox.shrink(),
                  ),
                ),
              const SizedBox(height: 12),
              Text(s.text('heading'), style: text.headlineSmall),
              if (s.text('subheading').isNotEmpty || s.text('text').isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(s.text('subheading') + s.text('text')),
                ),
            ],
          ),
        );
      case 'rich_text':
        return Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (s.text('heading').isNotEmpty) Text(s.text('heading'), style: text.titleLarge),
              Text(s.text('body')),
            ],
          ),
        );
      case 'category_grid':
        if (s.text('source') == 'manual') return const SizedBox.shrink();
        final cats = (ref.watch(categoriesProvider).value ?? [])
            .where((c) => c.parent == null)
            .toList();
        if (cats.isEmpty) return const SizedBox.shrink();
        return _Titled(
          title: s.text('heading'),
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final c in cats)
                ActionChip(label: Text(c.name), onPressed: () => context.push('/c/${c.slug}')),
            ],
          ),
        );
      default:
        final query = s.productQuery();
        if (query == null) return const SizedBox.shrink();
        final products = ref.watch(productsProvider(queryKey(query))).value ?? const [];
        if (products.isEmpty) return const SizedBox.shrink();
        return _Titled(
          title: s.text('heading'),
          child: SizedBox(
            height: 260,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: products.length,
              separatorBuilder: (_, _) => const SizedBox(width: 12),
              itemBuilder: (_, i) => SizedBox(width: 150, child: ProductTile(product: products[i])),
            ),
          ),
        );
    }
  }
}

class _Titled extends StatelessWidget {
  const _Titled({required this.title, required this.child});

  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (title.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Text(title, style: Theme.of(context).textTheme.titleLarge),
          ),
        child,
      ],
    ),
  );
}
