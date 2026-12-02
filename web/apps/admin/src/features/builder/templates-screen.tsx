"use client";

import * as adminApi from "@platform/api-client/admin";
import { type PageContent, PageView, fontStylesheetUrl } from "@platform/sections";
import { Alert, Badge, Button, Card, CardContent, EmptyState, PageHeader, cn } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

import { useBuilderMutations, useTemplates } from "./api";
import { useCatalogPreview } from "./catalog-preview";

type TemplateContent = {
  theme: Record<string, string>;
  pages: { slug: string; title: string; is_home: boolean; sections: PageContent["sections"] }[];
};

/** Card image: the generated preview screenshot, else the template's hero artwork. */
function Thumb({ code, src, name }: { code: string; src: string; name: string }) {
  const fallback = `/templates/${code}/hero.jpg`;
  const [url, setUrl] = useState<string | null>(src || fallback);
  if (!url) {
    return (
      <div className="grid aspect-[16/10] w-full place-items-center border-b border-border bg-muted text-sm text-muted-foreground">
        {name}
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- platform template artwork
    <img
      src={url}
      alt={`${name} preview`}
      loading="lazy"
      onError={() => setUrl(url === fallback ? null : fallback)}
      className="aspect-[16/10] w-full rounded-t-lg border-b border-border object-cover object-top"
    />
  );
}

function useApply() {
  const router = useRouter();
  const mut = useBuilderMutations();
  return {
    apply: (code: string, name: string) => {
      if (
        window.confirm(
          `Use "${name}"?\n\nYour page drafts and theme draft are replaced (the current drafts are kept in each page's history). Your live website does not change until you publish.`,
        )
      ) {
        mut.applyTemplate.mutate(code, { onSuccess: () => router.push(`/builder?applied=${encodeURIComponent(name)}`) });
      }
    },
    pending: mut.applyTemplate.isPending,
    error: mut.applyTemplate.error,
  };
}

export function TemplatesGalleryScreen() {
  const { me } = useSession();
  const templates = useTemplates();
  const { apply, pending, error } = useApply();
  const canApply = me.permissions.includes("builder.page.edit") && me.permissions.includes("builder.theme.edit");
  return (
    <div className="grid gap-6">
      <div>
        <Link href="/builder" className="text-sm text-muted-foreground underline">← Online store</Link>
        <PageHeader
          title="Choose a template"
          description="Start from a ready-made design, then change any text, image, color or section in the editor. Nothing goes live until you publish."
        />
      </div>
      {error ? <Alert variant="destructive">{(error as Error).message}</Alert> : null}
      {templates.data && templates.data.length === 0 ? <EmptyState>No templates available yet.</EmptyState> : null}
      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {(templates.data ?? []).map((t) => {
          const [name, label] = t.name.split(" · ");
          return (
            <Card key={t.code} className="overflow-hidden">
              <Link href={`/builder/templates/${t.code}`} aria-label={`Preview ${t.name}`}>
                <Thumb code={t.code} src={t.preview_image ?? ""} name={t.name} />
              </Link>
              <CardContent className="grid gap-3 pt-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-semibold">{name}</h2>
                    {label ? <Badge tone="neutral">{label}</Badge> : null}
                  </div>
                  <p className="mt-1 text-sm text-muted-foreground">{t.description || `${t.page_count} pages`}</p>
                </div>
                <div className="flex gap-2">
                  <Link href={`/builder/templates/${t.code}`} className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm font-medium">
                    Preview
                  </Link>
                  {canApply ? (
                    <Button size="sm" disabled={pending} onClick={() => apply(t.code, name ?? t.name)}>
                      Use this template
                    </Button>
                  ) : null}
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

const DEVICES = [
  { key: "desktop", label: "Desktop", width: "100%" },
  { key: "tablet", label: "Tablet", width: "820px" },
  { key: "mobile", label: "Mobile", width: "390px" },
] as const;

export function TemplatePreviewScreen({ code }: { code: string }) {
  const { me } = useSession();
  const tpl = useQuery({
    queryKey: ["/api/v1/admin/builder/templates", code],
    queryFn: async ({ signal }) => (await adminApi.builderTemplatesRetrieve(code, { signal })).data,
  });
  const [pageSlug, setPageSlug] = useState("home");
  const [device, setDevice] = useState<(typeof DEVICES)[number]["key"]>("desktop");
  const { apply, pending, error } = useApply();
  const content = tpl.data?.content as TemplateContent | undefined;
  const page = content?.pages.find((p) => (pageSlug === "home" ? p.is_home : p.slug === pageSlug)) ?? content?.pages[0];
  const pageContent: PageContent = { sections: page?.sections ?? [] };
  const { catalog, currency } = useCatalogPreview(pageContent);
  const canApply = me.permissions.includes("builder.page.edit") && me.permissions.includes("builder.theme.edit");
  if (tpl.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (tpl.isError || !content || !tpl.data) return <Alert variant="destructive">Template not found.</Alert>;
  const [name, label] = tpl.data.name.split(" · ");
  const fonts = fontStylesheetUrl(content.theme as never);
  return (
    <div className="grid gap-4">
      {fonts ? <link rel="stylesheet" href={fonts} precedence="default" /> : null}
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/builder/templates" className="text-sm text-muted-foreground underline">← All templates</Link>
        <h1 className="text-xl font-semibold">{name}</h1>
        {label ? <Badge tone="neutral">{label}</Badge> : null}
        <div className="ml-auto flex flex-wrap gap-2">
          {canApply ? <Button disabled={pending} onClick={() => apply(code, name ?? tpl.data.name)}>Use this template</Button> : null}
        </div>
      </div>
      <p className="text-sm text-muted-foreground">{tpl.data.description}</p>
      {error ? <Alert variant="destructive">{(error as Error).message}</Alert> : null}
      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Pages" className="flex flex-wrap gap-1">
          {content.pages.map((p) => {
            const key = p.is_home ? "home" : p.slug;
            return (
              <button key={key} role="tab" aria-selected={pageSlug === key} onClick={() => setPageSlug(key)}
                className={cn("rounded-md px-3 py-1.5 text-sm", pageSlug === key ? "bg-primary text-primary-foreground" : "border border-border")}>
                {p.title}
              </button>
            );
          })}
        </div>
        <div role="group" aria-label="Device" className="ml-auto flex gap-1">
          {DEVICES.map((d) => (
            <button key={d.key} aria-pressed={device === d.key} onClick={() => setDevice(d.key)}
              className={cn("rounded-md px-3 py-1.5 text-sm", device === d.key ? "bg-muted font-medium" : "text-muted-foreground")}>
              {d.label}
            </button>
          ))}
        </div>
      </div>
      <Card className="overflow-hidden bg-muted/40 p-3">
        {/* Links are inert in the preview: it shows the design, not a working store. */}
        <div
          data-testid="template-preview"
          className="mx-auto overflow-hidden rounded-md border border-border bg-background shadow-sm transition-all"
          style={{ width: DEVICES.find((d) => d.key === device)!.width, maxWidth: "100%", containerType: "inline-size" }}
          onClickCapture={(e) => { if ((e.target as HTMLElement).closest("a,button,form")) e.preventDefault(); }}
        >
          <PageView
            content={pageContent}
            theme={content.theme as never}
            ctx={{ storeName: me.tenant?.name ?? name ?? "Store", editing: false, catalog, currency }}
          />
        </div>
      </Card>
      <p className="text-xs text-muted-foreground">
        Product sections show your own products once you add them. All text and images can be changed after applying.
      </p>
    </div>
  );
}
