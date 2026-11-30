"use client";

import { ApiError } from "@platform/api-client/http";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  FormField,
  PageHeader,
} from "@platform/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { useBuilderMutations, usePages, useTemplates } from "./api";

export function PagesScreen() {
  const { me } = useSession();
  const router = useRouter();
  const pages = usePages();
  const templates = useTemplates();
  const mut = useBuilderMutations();
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const can = (p: string) => me.permissions.includes(p);
  const hasHome = (pages.data ?? []).some((p) => p.is_home);
  const err = mut.createPage.error ?? mut.applyTemplate.error ?? mut.duplicate.error ?? mut.remove.error;

  return (
    <div className="grid gap-6">
      <PageHeader
        title="Online store"
        description="Design your storefront pages with sections. Changes stay in draft until you publish."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link href="/builder/theme">Theme</Link>
            </Button>
            {can("builder.page.create") ? <Button onClick={() => setCreating(true)}>New page</Button> : null}
          </>
        }
      />
      {err ? <Alert variant="destructive">{err instanceof ApiError ? (Object.values(err.fields)[0]?.join(" ") ?? err.message) : "Something went wrong."}</Alert> : null}

      {!hasHome && can("builder.page.create") && pages.data ? (
        <Alert>
          Your store has no home page yet.{" "}
          <button
            type="button"
            className="underline"
            onClick={() => mut.createPage.mutateAsync({ title: "Home", is_home: true }).then((p) => router.push(`/builder/${p.id}`), () => undefined)}
          >
            Create a home page
          </button>{" "}
          or start from a template below.
        </Alert>
      ) : null}

      {creating ? (
        <Card>
          <CardContent className="pt-6">
            <form
              className="grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end"
              onSubmit={async (e) => {
                e.preventDefault();
                await mut.createPage.mutateAsync({ title, slug }).then((p) => router.push(`/builder/${p.id}`), () => undefined);
              }}
            >
              <FormField label="Page title" name="page-title" value={title} onChange={(e) => { setTitle(e.target.value); setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")); }} />
              <FormField label="Address" name="page-slug" hint={`/pages/${slug || "…"}`} value={slug} onChange={(e) => setSlug(e.target.value)} />
              <div className="flex gap-2">
                <Button type="submit" disabled={!title || !slug || mut.createPage.isPending}>Create</Button>
                <Button type="button" variant="ghost" onClick={() => setCreating(false)}>Cancel</Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-3">
        {(pages.data ?? []).map((p) => (
          <Card key={p.id}>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
              <div>
                <Link href={`/builder/${p.id}`} className="font-medium hover:underline">{p.title}</Link>{" "}
                {p.is_home ? <Badge tone="info">home</Badge> : null}{" "}
                {p.published_version_number ? <Badge tone="success">published v{p.published_version_number}</Badge> : <Badge>draft</Badge>}{" "}
                {p.scheduled_for ? <Badge tone="warning">scheduled {formatDateTime(p.scheduled_for)}</Badge> : null}
                <p className="text-xs text-muted-foreground">
                  {p.is_home ? "/" : `/pages/${p.slug}`} · edited {formatDateTime(p.updated_at)}
                  {p.source_template ? ` · from template ${p.source_template}` : ""}
                </p>
              </div>
              <div className="flex gap-2">
                <Button size="sm" asChild><Link href={`/builder/${p.id}`}>Edit</Link></Button>
                {can("builder.page.create") ? <Button size="sm" variant="outline" onClick={() => mut.duplicate.mutate(p.id)}>Duplicate</Button> : null}
                {!p.is_home && can("builder.page.delete") ? <Button size="sm" variant="ghost" onClick={() => mut.remove.mutate(p.id)}>Delete</Button> : null}
              </div>
            </CardContent>
          </Card>
        ))}
        {pages.data && pages.data.length === 0 ? <EmptyState>No pages yet.</EmptyState> : null}
      </div>

      <div>
        <h2 className="mb-3 text-lg font-semibold">Templates</h2>
        <p className="mb-3 text-sm text-muted-foreground">
          Applying a template replaces your page drafts and theme draft (your current drafts are kept in each page&apos;s version history). Nothing goes live until you publish.
        </p>
        {templates.data && templates.data.length === 0 ? <EmptyState>No templates available yet.</EmptyState> : null}
        <div className="grid gap-4 md:grid-cols-3">
          {(templates.data ?? []).map((t) => (
            <Card key={t.code}>
              <CardHeader>
                <CardTitle className="text-base">{t.name}</CardTitle>
                <CardDescription>{t.description || `${t.page_count} pages`}</CardDescription>
              </CardHeader>
              <CardContent>
                {can("builder.page.edit") && can("builder.theme.edit") ? (
                  <Button size="sm" variant="outline" disabled={mut.applyTemplate.isPending} onClick={() => mut.applyTemplate.mutate(t.code)}>
                    Use this template
                  </Button>
                ) : null}
              </CardContent>
            </Card>
          ))}
        </div>
        {mut.applyTemplate.isSuccess ? <Alert variant="success" className="mt-3">Template applied to your drafts. Review and publish each page.</Alert> : null}
      </div>
    </div>
  );
}
