/**
 * Pure editor operations on page content. The server re-validates everything;
 * these functions only keep the editor state consistent (ids, defaults, order).
 */
import type { Block, PageContent, Section } from "@platform/sections";

export interface FieldDef {
  name: string;
  label: string;
  kind: "text" | "textarea" | "url" | "image" | "color" | "number" | "select" | "multiselect" | "boolean" | "video" | "list";
  default: unknown;
  help?: string;
  max_length?: number;
  minimum?: number;
  maximum?: number;
  options?: { value: string; label: string }[];
  max_items?: number;
  fields?: FieldDef[];
}

export interface BlockTypeDef {
  type: string;
  label: string;
  fields: FieldDef[];
}

export interface SectionTypeDef {
  type: string;
  label: string;
  category: string;
  version: number;
  description: string;
  fields: FieldDef[];
  blocks: BlockTypeDef[];
  max_blocks: number;
}

export interface BuilderSchema {
  types: SectionTypeDef[];
  style_fields: FieldDef[];
  responsive_fields: FieldDef[];
  theme_fields: FieldDef[];
}

export function newId(prefix: "s" | "b"): string {
  const bytes = new Uint8Array(5);
  crypto.getRandomValues(bytes);
  return `${prefix}_${[...bytes].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export function defaultsFor(fields: FieldDef[]): Record<string, unknown> {
  return Object.fromEntries(
    fields.map((f) => [f.name, Array.isArray(f.default) ? structuredClone(f.default) : f.default]),
  );
}

export function createSection(type: SectionTypeDef, schema: BuilderSchema): Section {
  return {
    id: newId("s"),
    type: type.type,
    version: type.version,
    settings: defaultsFor(type.fields),
    style: defaultsFor(schema.style_fields) as Section["style"],
    responsive: {},
    blocks: [],
  };
}

export function createBlock(type: BlockTypeDef): Block {
  return { id: newId("b"), type: type.type, settings: defaultsFor(type.fields) };
}

export function insertSection(content: PageContent, section: Section, index?: number): PageContent {
  const sections = [...content.sections];
  sections.splice(index ?? sections.length, 0, section);
  return { sections };
}

export function updateSection(content: PageContent, id: string, patch: (s: Section) => Section): PageContent {
  return { sections: content.sections.map((s) => (s.id === id ? patch(s) : s)) };
}

export function removeSection(content: PageContent, id: string): PageContent {
  return { sections: content.sections.filter((s) => s.id !== id) };
}

export function duplicateSection(content: PageContent, id: string): { content: PageContent; newId?: string } {
  const index = content.sections.findIndex((s) => s.id === id);
  if (index < 0) return { content };
  const copy = structuredClone(content.sections[index]!);
  copy.id = newId("s");
  copy.blocks = copy.blocks.map((b) => ({ ...b, id: newId("b") }));
  return { content: insertSection(content, copy, index + 1), newId: copy.id };
}

export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  const next = [...items];
  const [item] = next.splice(from, 1);
  if (item !== undefined) next.splice(to, 0, item);
  return next;
}

export function moveSection(content: PageContent, activeId: string, overId: string): PageContent {
  const from = content.sections.findIndex((s) => s.id === activeId);
  const to = content.sections.findIndex((s) => s.id === overId);
  if (from < 0 || to < 0 || from === to) return content;
  return { sections: moveItem(content.sections, from, to) };
}

/** "Hidden" in the editor = hidden on every device on the storefront. */
export function isHidden(section: Section): boolean {
  const h = section.style.hide_on ?? [];
  return h.includes("desktop") && h.includes("tablet") && h.includes("mobile");
}

export function toggleHidden(section: Section): Section {
  return {
    ...section,
    style: { ...section.style, hide_on: isHidden(section) ? [] : ["desktop", "mobile", "tablet"] },
  };
}

export const DEVICE_WIDTH = { desktop: 1280, tablet: 820, mobile: 390 } as const;
