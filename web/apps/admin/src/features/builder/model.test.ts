import { describe, expect, it } from "vitest";

import {
  type BuilderSchema,
  createSection,
  duplicateSection,
  insertSection,
  isHidden,
  moveSection,
  removeSection,
  toggleHidden,
} from "./model";

const schema: BuilderSchema = {
  types: [
    { type: "rich_text", label: "Text", category: "Content", version: 1, description: "", blocks: [], max_blocks: 0,
      fields: [{ name: "body", label: "Body", kind: "textarea", default: "Hi" }] },
    { type: "footer", label: "Footer", category: "Footer", version: 1, description: "", blocks: [], max_blocks: 0,
      fields: [{ name: "columns", label: "Cols", kind: "list", default: [{ title: "Help" }] }] },
  ],
  style_fields: [{ name: "padding_top", label: "Top", kind: "select", default: "md" }],
  responsive_fields: [],
  theme_fields: [],
};

describe("builder model", () => {
  it("creates sections with defaults and unique ids", () => {
    const a = createSection(schema.types[0]!, schema);
    const b = createSection(schema.types[0]!, schema);
    expect(a.id).toMatch(/^s_[0-9a-f]{10}$/);
    expect(a.id).not.toBe(b.id);
    expect(a.settings).toEqual({ body: "Hi" });
    expect(a.style).toEqual({ padding_top: "md" });
  });

  it("does not share list defaults between sections", () => {
    const a = createSection(schema.types[1]!, schema);
    const b = createSection(schema.types[1]!, schema);
    (a.settings.columns as { title: string }[])[0]!.title = "Changed";
    expect((b.settings.columns as { title: string }[])[0]!.title).toBe("Help");
  });

  it("inserts, moves, duplicates and removes", () => {
    const [x, y, z] = [0, 1, 0].map((i) => createSection(schema.types[i]!, schema));
    let content = insertSection(insertSection(insertSection({ sections: [] }, x!), y!), z!);
    content = moveSection(content, z!.id, x!.id);
    expect(content.sections.map((s) => s.id)).toEqual([z!.id, x!.id, y!.id]);
    const dup = duplicateSection(content, x!.id);
    expect(dup.content.sections).toHaveLength(4);
    expect(dup.content.sections[2]!.id).toBe(dup.newId);
    expect(dup.newId).not.toBe(x!.id);
    expect(removeSection(dup.content, y!.id).sections).toHaveLength(3);
  });

  it("toggles hidden on every device", () => {
    const s = createSection(schema.types[0]!, schema);
    expect(isHidden(toggleHidden(s))).toBe(true);
    expect(isHidden(toggleHidden(toggleHidden(s)))).toBe(false);
  });
});
