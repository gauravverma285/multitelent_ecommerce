import type { ReactNode } from "react";

import { safeHref } from "./style";

/**
 * Store policy text (Phase 16): a small, safe format, rendered as React elements only.
 *
 * - Blocks are separated by blank lines.
 * - `# Heading` and `## Subheading`.
 * - Lines starting with `- ` are list items; indented lines continue the item above.
 * - `[label](https://…)`, `[label](/path)` and `[label](mailto:…)` are links; any other target is
 *   shown as plain text.
 *
 * Everything else is text: React escapes it, and no HTML is ever interpreted.
 */
export type PolicyBlock =
  | { type: "h2" | "h3" | "p"; text: string }
  | { type: "ul"; items: string[] };

export function parsePolicyText(body: string): PolicyBlock[] {
  const blocks: PolicyBlock[] = [];
  let para: string[] = [];
  let list: string[] | null = null;
  const flush = () => {
    if (para.length) blocks.push({ type: "p", text: para.join(" ") });
    if (list) blocks.push({ type: "ul", items: list });
    para = [];
    list = null;
  };
  for (const raw of body.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flush();
      continue;
    }
    const heading = /^(#{1,2})\s+(.*)$/.exec(line);
    if (heading) {
      flush();
      blocks.push({ type: heading[1] === "#" ? "h2" : "h3", text: (heading[2] ?? "").trim() });
      continue;
    }
    const item = /^\s*-\s+(.*)$/.exec(line);
    if (item) {
      if (para.length) {
        blocks.push({ type: "p", text: para.join(" ") });
        para = [];
      }
      list = list ?? [];
      list.push((item[1] ?? "").trim());
      continue;
    }
    if (list && /^\s+/.test(raw)) {
      list[list.length - 1] += ` ${line.trim()}`;
      continue;
    }
    if (list) flush();
    para.push(line.trim());
  }
  flush();
  return blocks;
}

function linkTarget(url: string): string | null {
  if (/^mailto:[^\s<>"]+@[^\s<>"]+$/i.test(url)) return url;
  const safe = safeHref(url);
  return safe === "#" ? null : safe;
}

/** Text with `[label](url)` links; unsafe targets stay as plain text. */
export function PolicyInline({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  const re = /\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const [whole, label = "", url = ""] = m;
    const href = linkTarget(url);
    parts.push(
      href ? (
        <a key={m.index} href={href} rel={href.startsWith("/") ? undefined : "noopener noreferrer"}>
          {label}
        </a>
      ) : (
        whole
      ),
    );
    last = m.index + whole.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <>{parts}</>;
}

export function PolicyText({ body, className }: { body: string; className?: string }) {
  return (
    <div className={className ?? "cp-policy"}>
      {parsePolicyText(body).map((b, i) => {
        if (b.type === "ul")
          return (
            <ul key={i}>
              {b.items.map((it, j) => (
                <li key={j}>
                  <PolicyInline text={it} />
                </li>
              ))}
            </ul>
          );
        const Tag = b.type;
        return (
          <Tag key={i}>
            <PolicyInline text={b.text} />
          </Tag>
        );
      })}
    </div>
  );
}
