/// Store policies (Phase 16): terms, privacy, refund and shipping pages, shown in the apps.
///
/// The text uses the same small format as the storefront (`@platform/sections` policy-text):
/// blank lines between blocks, `#` / `##` headings, `- ` list items (indented lines continue the
/// item) and `[label](url)` links. It is rendered as plain Flutter text: nothing is interpreted as
/// HTML, and links are shown as their label followed by the address.
library;

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'providers.dart';

class PolicyDocument {
  const PolicyDocument({
    required this.kind,
    required this.title,
    required this.body,
    required this.updatedAt,
  });

  factory PolicyDocument.fromJson(Map<String, dynamic> json) => PolicyDocument(
    kind: json['kind'] as String,
    title: json['title'] as String,
    body: json['body'] as String,
    updatedAt: DateTime.parse(json['updated_at'] as String),
  );

  final String kind;
  final String title;
  final String body;
  final DateTime updatedAt;
}

const policyKinds = {'terms', 'privacy', 'refund', 'shipping'};

class PolicyRepository {
  PolicyRepository(this._client);

  final ApiClient _client;

  Future<PolicyDocument> fetch(String kind) async {
    if (!policyKinds.contains(kind)) {
      throw ApiException(status: 404, code: 'not_found', message: 'No such policy.');
    }
    try {
      final res = await _client.dio.get<Map<String, dynamic>>('/api/v1/store/policies/$kind');
      return PolicyDocument.fromJson(res.data!);
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}

final policyRepositoryProvider = Provider<PolicyRepository>(
  (ref) => PolicyRepository(ref.watch(apiClientProvider)),
);

final policyProvider = FutureProvider.autoDispose.family<PolicyDocument, String>(
  (ref, kind) => ref.watch(policyRepositoryProvider).fetch(kind),
);

// --- format ----------------------------------------------------------------------------------

enum PolicyBlockType { h2, h3, p, ul }

class PolicyBlock {
  const PolicyBlock(this.type, {this.text = '', this.items = const []});

  final PolicyBlockType type;
  final String text;
  final List<String> items;

  @override
  bool operator ==(Object other) =>
      other is PolicyBlock &&
      other.type == type &&
      other.text == text &&
      other.items.length == items.length &&
      Iterable.generate(items.length).every((i) => other.items[i] == items[i]);

  @override
  int get hashCode => Object.hash(type, text, Object.hashAll(items));

  @override
  String toString() => 'PolicyBlock($type, $text, $items)';
}

final _heading = RegExp(r'^(#{1,2})\s+(.*)$');
final _item = RegExp(r'^\s*-\s+(.*)$');
final _indent = RegExp(r'^\s+');
final _link = RegExp(r'\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)');

List<PolicyBlock> parsePolicyText(String body) {
  final blocks = <PolicyBlock>[];
  var para = <String>[];
  List<String>? list;
  void flush() {
    if (para.isNotEmpty) blocks.add(PolicyBlock(PolicyBlockType.p, text: para.join(' ')));
    if (list != null) blocks.add(PolicyBlock(PolicyBlockType.ul, items: list!));
    para = [];
    list = null;
  }

  for (final raw in body.replaceAll('\r\n', '\n').replaceAll('\r', '\n').split('\n')) {
    final line = raw.trimRight();
    if (line.trim().isEmpty) {
      flush();
      continue;
    }
    final h = _heading.firstMatch(line);
    if (h != null) {
      flush();
      final type = h.group(1) == '#' ? PolicyBlockType.h2 : PolicyBlockType.h3;
      blocks.add(PolicyBlock(type, text: (h.group(2) ?? '').trim()));
      continue;
    }
    final item = _item.firstMatch(line);
    if (item != null) {
      if (para.isNotEmpty) {
        blocks.add(PolicyBlock(PolicyBlockType.p, text: para.join(' ')));
        para = [];
      }
      (list ??= []).add((item.group(1) ?? '').trim());
      continue;
    }
    if (list != null && _indent.hasMatch(raw)) {
      list!.last = '${list!.last} ${line.trim()}';
      continue;
    }
    if (list != null) flush();
    para.add(line.trim());
  }
  flush();
  return blocks;
}

/// `[label](url)` → `label (url)`; relative links and mail links keep only what is useful.
String policyPlainText(String text) => text.replaceAllMapped(_link, (m) {
  final label = m.group(1)!;
  final url = m.group(2)!;
  if (url.startsWith('/')) return label;
  final address = url.startsWith('mailto:') ? url.substring(7) : url;
  return address == label ? label : '$label ($address)';
});

// --- widgets ---------------------------------------------------------------------------------

class PolicyBody extends StatelessWidget {
  const PolicyBody({super.key, required this.body});

  final String body;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final children = <Widget>[];
    for (final b in parsePolicyText(body)) {
      switch (b.type) {
        case PolicyBlockType.h2:
          children.add(
            Padding(
              padding: const EdgeInsets.only(top: 20, bottom: 6),
              child: Text(policyPlainText(b.text), style: t.titleMedium),
            ),
          );
        case PolicyBlockType.h3:
          children.add(
            Padding(
              padding: const EdgeInsets.only(top: 14, bottom: 4),
              child: Text(policyPlainText(b.text), style: t.titleSmall),
            ),
          );
        case PolicyBlockType.p:
          children.add(
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Text(policyPlainText(b.text), style: t.bodyMedium),
            ),
          );
        case PolicyBlockType.ul:
          for (final it in b.items) {
            children.add(
              Padding(
                padding: const EdgeInsets.only(left: 8, bottom: 6),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('•  '),
                    Expanded(child: Text(policyPlainText(it), style: t.bodyMedium)),
                  ],
                ),
              ),
            );
          }
          children.add(const SizedBox(height: 4));
      }
    }
    return SelectionArea(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: children),
    );
  }
}

class PolicyScreen extends ConsumerWidget {
  const PolicyScreen({super.key, required this.kind});

  final String kind;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final policy = ref.watch(policyProvider(kind));
    return Scaffold(
      appBar: AppBar(title: Text(policy.value?.title ?? 'Policy')),
      body: policy.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              e is ApiException && e.status == 404
                  ? 'This policy is not available.'
                  : 'The policy could not be loaded. Check your connection and try again.',
              textAlign: TextAlign.center,
            ),
          ),
        ),
        data: (p) => ListView(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 32),
          children: [
            Text(
              'Last updated ${MaterialLocalizations.of(context).formatMediumDate(p.updatedAt.toLocal())}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 8),
            PolicyBody(body: p.body),
          ],
        ),
      ),
    );
  }
}

/// List tiles for the store's published policies; nothing when none are published.
class PolicyLinks extends ConsumerWidget {
  const PolicyLinks({super.key, required this.onOpen, this.compact = false});

  /// Opens a policy (each app routes to its own `PolicyScreen` path).
  final void Function(String kind) onOpen;

  /// Small text links in a wrap (sign-in screens) instead of list tiles.
  final bool compact;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final policies = ref.watch(storeBootstrapProvider).value?.policies ?? const [];
    if (policies.isEmpty) return const SizedBox.shrink();
    if (compact) {
      return Wrap(
        alignment: WrapAlignment.center,
        children: [
          for (final p in policies)
            TextButton(
              style: TextButton.styleFrom(textStyle: Theme.of(context).textTheme.bodySmall),
              onPressed: () => onOpen(p.kind),
              child: Text(p.title),
            ),
        ],
      );
    }
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final p in policies)
          ListTile(
            leading: const Icon(Icons.description_outlined),
            title: Text(p.title),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => onOpen(p.kind),
          ),
      ],
    );
  }
}
