import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PageView, PolicyText, parsePolicyText } from "./index";

const html = (body: string) => renderToStaticMarkup(<PolicyText body={body} />);

describe("policy text", () => {
  it("parses headings, paragraphs and lists with continuation lines", () => {
    const blocks = parsePolicyText(
      "Intro line one\nline two\n\n# Orders\n\n- first item\n  continues here\n- second\n\n## Small\nText",
    );
    expect(blocks).toEqual([
      { type: "p", text: "Intro line one line two" },
      { type: "h2", text: "Orders" },
      { type: "ul", items: ["first item continues here", "second"] },
      { type: "h3", text: "Small" },
      { type: "p", text: "Text" },
    ]);
  });

  it("escapes HTML instead of interpreting it", () => {
    const out = html('<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">');
    expect(out).not.toContain("<script>");
    expect(out).not.toContain("<img");
    expect(out).toContain("&lt;script&gt;");
  });

  it("links only safe targets", () => {
    const out = html(
      "[Shop](https://shop.example) [Home](/) [Mail](mailto:help@shop.example) " +
        "[Bad](javascript:alert(1)) [Proto](//evil.example) [Data](data:text/html,x)",
    );
    expect(out).toContain('href="https://shop.example"');
    expect(out).toContain('href="/"');
    expect(out).toContain('href="mailto:help@shop.example"');
    expect(out).not.toContain("javascript:alert(1)\"");
    expect(out).not.toMatch(/href="(javascript|data|\/\/)/);
    expect(out).toContain("[Bad](javascript:alert(1))");
  });

  it("footer section lists published policies", () => {
    const footer = {
      id: "f", type: "footer", version: 1, settings: {}, style: {}, responsive: {}, blocks: [],
    };
    const out = renderToStaticMarkup(
      <PageView
        content={{ sections: [footer] }}
        ctx={{ storeName: "Demo", editing: false, policies: [{ kind: "terms", title: "Terms" }] }}
      />,
    );
    expect(out).toContain('href="/policies/terms"');
    expect(out).toContain("Terms");
  });
});

describe("safeSrcset", () => {
  it("keeps safe candidates with width descriptors only", async () => {
    const { safeSrcset } = await import("./index");
    expect(safeSrcset("/media/a_w320.webp 320w, /media/a.jpg 1000w")).toBe("/media/a_w320.webp 320w, /media/a.jpg 1000w");
    expect(safeSrcset("https://cdn.example/a.webp 640w")).toBe("https://cdn.example/a.webp 640w");
    expect(safeSrcset("javascript:alert(1) 320w")).toBeUndefined();
    expect(safeSrcset("/a.webp 2x")).toBeUndefined();
    expect(safeSrcset("//evil.example/a.webp 320w")).toBeUndefined();
    expect(safeSrcset("")).toBeUndefined();
  });
});
