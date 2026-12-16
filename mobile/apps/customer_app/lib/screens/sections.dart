import 'dart:async';

import 'package:commerce_core/commerce_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import 'catalog_widgets.dart';

/// Opens a builder link: app screens for store paths the app has (products, categories, cart…),
/// the browser for other store pages and https links. Anything else is ignored.
Future<void> openSectionLink(BuildContext context, WidgetRef ref, String raw) async {
  final url = raw.trim();
  if (url.isEmpty) return;
  if (url.startsWith('/') && !url.startsWith('//')) {
    final path = Uri.parse(url).path;
    const screens = {'/', '/categories', '/cart', '/search', '/wishlist', '/orders', '/account'};
    if (screens.contains(path) || path.startsWith('/p/') || path.startsWith('/c/')) {
      context.push(url);
      return;
    }
    await _launch(Uri.parse(absoluteMediaUrl(ref, url)));
    return;
  }
  final uri = Uri.tryParse(url);
  if (uri != null && uri.scheme == 'https') await _launch(uri);
}

Future<void> _launch(Uri uri) async {
  try {
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  } on Object {
    return; // no browser: nothing to do
  }
}

Widget _image(WidgetRef ref, String url, {double? height, double? width, BoxFit? fit}) =>
    Image.network(
      absoluteMediaUrl(ref, url),
      height: height,
      width: width,
      fit: fit ?? BoxFit.cover,
      errorBuilder: (_, _, _) => SizedBox(height: height, width: width),
    );

Widget _heading(BuildContext context, String text) => text.isEmpty
    ? const SizedBox.shrink()
    : Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Text(text, style: Theme.of(context).textTheme.titleLarge),
      );

Widget _padded(Widget child) => Padding(padding: const EdgeInsets.all(16), child: child);

Color? _hex(String v) {
  final m = RegExp(r'^#([0-9a-fA-F]{6})$').firstMatch(v.trim());
  return m == null ? null : Color(0xFF000000 | int.parse(m.group(1)!, radix: 16));
}

// ---------------------------------------------------------------------------
// Image slider
// ---------------------------------------------------------------------------
class ImageSliderSection extends ConsumerStatefulWidget {
  const ImageSliderSection({super.key, required this.section});

  final PageSection section;

  @override
  ConsumerState<ImageSliderSection> createState() => _ImageSliderSectionState();
}

class _ImageSliderSectionState extends ConsumerState<ImageSliderSection> {
  final _pages = PageController();
  Timer? _timer;
  int _index = 0;

  List<PageItem> get _slides => widget.section.items('slides').take(8).toList();

  @override
  void initState() {
    super.initState();
    final s = widget.section;
    if (s.flag('autoplay', fallback: true) && _slides.length > 1) {
      final seconds = s.number('interval', 5).clamp(2, 20);
      _timer = Timer.periodic(Duration(seconds: seconds), (_) {
        if (!_pages.hasClients) return;
        final next = (_index + 1) % _slides.length;
        _pages.animateToPage(
          next,
          duration: const Duration(milliseconds: 400),
          curve: Curves.easeInOut,
        );
      });
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    _pages.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final slides = _slides;
    if (slides.isEmpty) return const SizedBox.shrink();
    final scheme = Theme.of(context).colorScheme;
    return Column(
      children: [
        SizedBox(
          height: 220,
          child: PageView.builder(
            key: const Key('image-slider'),
            controller: _pages,
            itemCount: slides.length,
            onPageChanged: (i) => setState(() => _index = i),
            itemBuilder: (_, i) {
              final slide = slides[i];
              return Stack(
                fit: StackFit.expand,
                children: [
                  if (slide.text('image').isNotEmpty)
                    _image(ref, slide.text('image'))
                  else
                    ColoredBox(color: scheme.primaryContainer),
                  DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [Colors.transparent, Colors.black.withValues(alpha: 0.55)],
                      ),
                    ),
                  ),
                  Positioned(
                    left: 16,
                    right: 16,
                    bottom: 16,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (slide.text('heading').isNotEmpty)
                          Text(
                            slide.text('heading'),
                            style: Theme.of(context).textTheme.headlineSmall
                                ?.copyWith(color: Colors.white),
                          ),
                        if (slide.text('text').isNotEmpty)
                          Text(slide.text('text'), style: const TextStyle(color: Colors.white)),
                        if (slide.text('button_label').isNotEmpty &&
                            slide.text('button_url').isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(top: 8),
                            child: FilledButton(
                              onPressed: () =>
                                  openSectionLink(context, ref, slide.text('button_url')),
                              child: Text(slide.text('button_label')),
                            ),
                          ),
                      ],
                    ),
                  ),
                ],
              );
            },
          ),
        ),
        if (slides.length > 1)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                for (var i = 0; i < slides.length; i++)
                  Container(
                    width: 8,
                    height: 8,
                    margin: const EdgeInsets.symmetric(horizontal: 3),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: i == _index ? scheme.primary : scheme.outlineVariant,
                    ),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// Video: a preview tile that opens the video
// ---------------------------------------------------------------------------
class VideoSection extends ConsumerWidget {
  const VideoSection({super.key, required this.section});

  final PageSection section;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final video = VideoLink.parse(section.text('video'));
    if (video == null) return const SizedBox.shrink();
    final thumb = video.thumbnailUrl;
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading(context, section.text('heading')),
          Semantics(
            button: true,
            label: 'Play video',
            child: InkWell(
              key: const Key('video-play'),
              onTap: () => _launch(video.watchUrl),
              child: AspectRatio(
                aspectRatio: 16 / 9,
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      const ColoredBox(color: Colors.black87),
                      if (thumb != null)
                        Image.network(
                          thumb,
                          fit: BoxFit.cover,
                          errorBuilder: (_, _, _) => const SizedBox.shrink(),
                        ),
                      const Center(
                        child: Icon(Icons.play_circle_fill, size: 64, color: Colors.white),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          if (section.text('caption').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text(section.text('caption'), style: Theme.of(context).textTheme.bodySmall),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Testimonials
// ---------------------------------------------------------------------------
class TestimonialsSection extends ConsumerWidget {
  const TestimonialsSection({super.key, required this.section});

  final PageSection section;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = section.items('items').where((i) => i.text('quote').isNotEmpty).take(12).toList();
    if (items.isEmpty) return const SizedBox.shrink();
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading(context, section.text('heading')),
          SizedBox(
            height: 200,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: items.length,
              separatorBuilder: (_, _) => const SizedBox(width: 12),
              itemBuilder: (_, i) {
                final t = items[i];
                final rating = t.number('rating', 5).clamp(1, 5);
                return SizedBox(
                  width: 260,
                  child: Card(
                    margin: EdgeInsets.zero,
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Semantics(
                            label: '$rating out of 5 stars',
                            child: Row(
                              children: [
                                for (var s = 1; s <= 5; s++)
                                  Icon(
                                    s <= rating ? Icons.star : Icons.star_border,
                                    size: 16,
                                    color: Colors.amber.shade700,
                                  ),
                              ],
                            ),
                          ),
                          const SizedBox(height: 6),
                          Expanded(
                            child: Text('“${t.text('quote')}”', overflow: TextOverflow.fade),
                          ),
                          Row(
                            children: [
                              if (t.text('avatar').isNotEmpty)
                                Padding(
                                  padding: const EdgeInsets.only(right: 8),
                                  child: ClipOval(
                                    child: _image(ref, t.text('avatar'), height: 32, width: 32),
                                  ),
                                ),
                              Expanded(
                                child: Text(
                                  [
                                    t.text('author'),
                                    t.text('role'),
                                  ].where((x) => x.isNotEmpty).join(' · '),
                                  style: Theme.of(context).textTheme.labelLarge,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Brand logos
// ---------------------------------------------------------------------------
class BrandLogosSection extends ConsumerWidget {
  const BrandLogosSection({super.key, required this.section});

  final PageSection section;

  static const _gray = ColorFilter.matrix([
    0.2126, 0.7152, 0.0722, 0, 0, //
    0.2126, 0.7152, 0.0722, 0, 0, //
    0.2126, 0.7152, 0.0722, 0, 0, //
    0, 0, 0, 1, 0,
  ]);

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final logos = section
        .items('logos')
        .where((l) => l.text('image').isNotEmpty || l.text('name').isNotEmpty)
        .take(16)
        .toList();
    if (logos.isEmpty) return const SizedBox.shrink();
    final gray = section.flag('grayscale', fallback: true);
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading(context, section.text('heading')),
          Wrap(
            spacing: 16,
            runSpacing: 12,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              for (final l in logos)
                InkWell(
                  onTap: l.text('url').isEmpty
                      ? null
                      : () => openSectionLink(context, ref, l.text('url')),
                  child: l.text('image').isEmpty
                      ? Text(l.text('name'), style: Theme.of(context).textTheme.titleMedium)
                      : Semantics(
                          label: l.text('name'),
                          image: true,
                          child: gray
                              ? ColorFiltered(
                                  colorFilter: _gray,
                                  child: _image(
                                    ref,
                                    l.text('image'),
                                    height: 40,
                                    width: 96,
                                    fit: BoxFit.contain,
                                  ),
                                )
                              : _image(
                                  ref,
                                  l.text('image'),
                                  height: 40,
                                  width: 96,
                                  fit: BoxFit.contain,
                                ),
                        ),
                ),
            ],
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Newsletter
// ---------------------------------------------------------------------------
class NewsletterSection extends ConsumerStatefulWidget {
  const NewsletterSection({super.key, required this.section});

  final PageSection section;

  @override
  ConsumerState<NewsletterSection> createState() => _NewsletterSectionState();
}

class _NewsletterSectionState extends ConsumerState<NewsletterSection> {
  final _email = TextEditingController();
  final _form = GlobalKey<FormState>();
  bool _busy = false;
  bool _done = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(catalogRepositoryProvider).subscribe(_email.text.trim());
      setState(() => _done = true);
    } on ApiException catch (e) {
      setState(
        () => _error = e.fields['email']?.join(' ') ?? 'Something went wrong. Please try again.',
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.section;
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading(context, s.text('heading')),
          if (s.text('text').isNotEmpty) Text(s.text('text')),
          const SizedBox(height: 10),
          if (_done)
            const Text('Thanks for subscribing!', key: Key('newsletter-done'))
          else
            Form(
              key: _form,
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: TextFormField(
                      key: const Key('newsletter-email'),
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      decoration: InputDecoration(
                        hintText: s.text('placeholder').isEmpty
                            ? 'Your email'
                            : s.text('placeholder'),
                        errorText: _error,
                      ),
                      validator: (v) =>
                          RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v?.trim() ?? '')
                          ? null
                          : 'Enter a valid email address.',
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    key: const Key('newsletter-submit'),
                    onPressed: _busy ? null : _submit,
                    child: Text(
                      s.text('button_label').isEmpty ? 'Subscribe' : s.text('button_label'),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Columns (nested text / image / button blocks)
// ---------------------------------------------------------------------------
class ColumnsSection extends ConsumerWidget {
  const ColumnsSection({super.key, required this.section});

  final PageSection section;

  Widget _block(BuildContext context, WidgetRef ref, PageSection b) {
    switch (b.type) {
      case 'text':
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (b.text('heading').isNotEmpty)
              Text(b.text('heading'), style: Theme.of(context).textTheme.titleMedium),
            if (b.text('body').isNotEmpty) Text(b.text('body')),
          ],
        );
      case 'image':
        if (b.text('image').isEmpty) return const SizedBox.shrink();
        final image = Semantics(
          label: b.text('alt'),
          image: true,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: _image(ref, b.text('image'), height: 140, width: double.infinity),
          ),
        );
        return b.text('url').isEmpty
            ? image
            : InkWell(onTap: () => openSectionLink(context, ref, b.text('url')), child: image);
      case 'button':
        if (b.text('button_label').isEmpty || b.text('button_url').isEmpty) {
          return const SizedBox.shrink();
        }
        return Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton(
            onPressed: () => openSectionLink(context, ref, b.text('button_url')),
            child: Text(b.text('button_label')),
          ),
        );
      default:
        return const SizedBox.shrink();
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final blocks = section.blocks.take(12).toList();
    if (blocks.isEmpty) return const SizedBox.shrink();
    final count = section.number('count', 3).clamp(2, 4);
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading(context, section.text('heading')),
          LayoutBuilder(
            builder: (context, box) {
              // Phones get fewer, wider columns than the web layout asks for.
              final cols = count.clamp(1, (box.maxWidth / 160).floor().clamp(1, 4));
              final width = (box.maxWidth - 12 * (cols - 1)) / cols;
              return Wrap(
                spacing: 12,
                runSpacing: 12,
                children: [
                  for (final b in blocks) SizedBox(width: width, child: _block(context, ref, b)),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Bento grid
// ---------------------------------------------------------------------------
class BentoGridSection extends ConsumerWidget {
  const BentoGridSection({super.key, required this.section});

  final PageSection section;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tiles = section.blocks.where((b) => b.type == 'tile').take(6).toList();
    if (tiles.isEmpty) return const SizedBox.shrink();
    final text = Theme.of(context).textTheme;
    return _padded(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (section.text('eyebrow').isNotEmpty)
            Text(section.text('eyebrow').toUpperCase(), style: text.labelMedium),
          _heading(context, section.text('heading')),
          if (section.text('text').isNotEmpty)
            Padding(padding: const EdgeInsets.only(bottom: 10), child: Text(section.text('text'))),
          LayoutBuilder(
            builder: (context, box) {
              final half = (box.maxWidth - 12) / 2;
              return Wrap(
                spacing: 12,
                runSpacing: 12,
                children: [
                  for (final (i, t) in tiles.indexed) _tile(context, ref, t, i, half, box.maxWidth),
                ],
              );
            },
          ),
        ],
      ),
    );
  }

  Widget _tile(
    BuildContext context,
    WidgetRef ref,
    PageSection t,
    int i,
    double half,
    double full,
  ) {
    final size = t.text('size');
    final wide = size == 'wide' || size == 'large';
    final tall = size == 'tall' || size == 'large';
    final bg = _hex(t.text('background_color')) ?? Theme.of(context).colorScheme.surfaceContainer;
    final fg = _hex(t.text('text_color')) ?? Theme.of(context).colorScheme.onSurface;
    final hasImage = t.text('image').isNotEmpty;
    final body = Container(
      key: Key('bento-$i'),
      width: wide ? full : half,
      height: tall ? 260 : 170,
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(12)),
      child: Stack(
        fit: StackFit.expand,
        children: [
          if (hasImage) _image(ref, t.text('image')),
          if (hasImage)
            DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [Colors.transparent, Colors.black.withValues(alpha: 0.6)],
                ),
              ),
            ),
          Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                if (t.text('heading').isNotEmpty)
                  Text(
                    t.text('heading'),
                    style: Theme.of(context).textTheme.titleMedium
                        ?.copyWith(color: hasImage ? Colors.white : fg),
                  ),
                if (t.text('text').isNotEmpty)
                  Text(
                    t.text('text'),
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: hasImage ? Colors.white : fg),
                  ),
                if (t.text('label').isNotEmpty && t.text('url').isNotEmpty)
                  Text(
                    '${t.text('label')} →',
                    style: TextStyle(
                      color: hasImage ? Colors.white : fg,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
    return t.text('url').isEmpty
        ? body
        : InkWell(onTap: () => openSectionLink(context, ref, t.text('url')), child: body);
  }
}
