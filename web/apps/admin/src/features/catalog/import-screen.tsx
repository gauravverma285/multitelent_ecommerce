"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { CatalogNav } from "./catalog-nav";

const BASE = "/api/v1/admin/catalog/imports";
const LIST_KEY = [BASE];
const RUNNING = new Set(["checking", "applying"]);
const ACTION_LABEL: Record<string, string> = { create: "New", update: "Update", unchanged: "No change", error: "Error" };
const STATUS_LABEL: Record<string, string> = {
  checking: "Checking…",
  ready: "Checked",
  applying: "Importing…",
  done: "Imported",
  failed: "Could not read the file",
};

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function ImportScreen() {
  const { me } = useSession();
  const canImport = me.permissions.includes("catalog.product.import");
  const canExport = me.permissions.includes("catalog.product.export");
  const [jobId, setJobId] = useState<string | null>(null);
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Import and export products"
        description="Edit many products at once in a spreadsheet. Export your catalog, change it, and import the file. Nothing changes until you have checked the file and confirmed."
      />
      <CatalogNav />
      <div className="grid gap-6 lg:grid-cols-2">
        {canExport ? (
          <Card>
            <CardHeader><CardTitle className="text-base">Export</CardTitle></CardHeader>
            <CardContent className="grid gap-3 text-sm">
              <p>Every product, one row per variant, with prices, options, attributes, category and GST.</p>
              <div><a className="inline-flex h-9 items-center rounded-md border border-border px-3" href={`${BASE}/export`}>Download products.csv</a></div>
            </CardContent>
          </Card>
        ) : null}
        {canImport ? <UploadCard onUploaded={setJobId} /> : null}
      </div>
      {canImport && jobId ? <JobCard id={jobId} /> : null}
      {canImport ? <RecentImports onOpen={setJobId} /> : null}
    </div>
  );
}

function UploadCard({ onUploaded }: { onUploaded: (id: string) => void }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const upload = useMutation({
    mutationFn: async (file: File) => (await adminApi.catalogImportsCreate({ file })).data,
    onSuccess: (job) => {
      onUploaded(job.id);
      void qc.invalidateQueries({ queryKey: LIST_KEY });
      if (input.current) input.current.value = "";
    },
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Import</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p>
          Rows are matched by SKU: an existing SKU updates that variant, a new SKU is added to the product with the same <code>handle</code>, or creates a new product.
          Product details are read from the product&apos;s first row that has a name. Columns you leave out are not changed.
        </p>
        <p className="text-muted-foreground">
          CSV UTF-8, up to 5 MB and 20,000 rows. <a className="underline" href={`${BASE}/template`}>Download an empty template</a>.
        </p>
        {upload.error ? <Alert variant="destructive">{errText(upload.error)}</Alert> : null}
        <label className="grid gap-1">
          <span className="font-medium">CSV file</span>
          <input
            ref={input}
            type="file"
            accept=".csv,text/csv"
            disabled={upload.isPending}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); }}
          />
        </label>
        {upload.isPending ? <p className="text-muted-foreground">Uploading…</p> : null}
      </CardContent>
    </Card>
  );
}

function JobCard({ id }: { id: string }) {
  const qc = useQueryClient();
  const [filter, setFilter] = useState<"changes" | "error" | "all">("changes");
  const job = useQuery({
    queryKey: [BASE, id],
    queryFn: async ({ signal }) => (await adminApi.catalogImportsRetrieve(id, { signal })).data,
    refetchInterval: (q) => (q.state.data && RUNNING.has(q.state.data.status) ? 1500 : false),
  });
  const apply = useMutation({
    mutationFn: async () => (await adminApi.catalogImportsApplyCreate(id)).data,
    onSuccess: (d) => { qc.setQueryData([BASE, id], d); void qc.invalidateQueries({ queryKey: LIST_KEY }); },
  });
  const j = job.data;
  if (!j) return null;
  const s = j.summary;
  const changes = (s.create ?? 0) + (s.update ?? 0);
  const rows = j.results.filter((r) => filter === "all" || (filter === "error" ? r.action === "error" : r.action !== "unchanged"));
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2 text-base">
          {j.filename}
          <Badge tone={j.status === "failed" ? "danger" : j.status === "done" ? "success" : "neutral"}>{STATUS_LABEL[j.status] ?? j.status}</Badge>
        </CardTitle>
        {s.error ? <a className="text-sm underline" href={`${BASE}/${j.id}/errors`}>Download errors (CSV)</a> : null}
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {j.problem ? <Alert variant="destructive">{j.problem}</Alert> : null}
        {RUNNING.has(j.status) ? <p className="text-muted-foreground" role="status">{j.status === "checking" ? "Checking every row…" : "Importing… you can leave this page."}</p> : null}
        {!RUNNING.has(j.status) && !j.problem ? (
          <>
            <ul className="flex flex-wrap gap-4" aria-label="Import summary">
              <li><strong>{s.create ?? 0}</strong> new</li>
              <li><strong>{s.update ?? 0}</strong> to update</li>
              <li><strong>{s.unchanged ?? 0}</strong> unchanged</li>
              <li className={s.error ? "text-red-700" : ""}><strong>{s.error ?? 0}</strong> with errors</li>
              <li className="text-muted-foreground">{j.row_count} rows</li>
            </ul>
            {j.status === "ready" ? (
              changes ? (
                <div className="flex flex-wrap items-center gap-3">
                  <Button onClick={() => apply.mutate()} disabled={apply.isPending}>
                    Import {changes} product{changes === 1 ? "" : "s"}
                  </Button>
                  {s.error ? <span className="text-muted-foreground">Products with errors are skipped. Fix them and import the file again.</span> : null}
                </div>
              ) : <p>Nothing to import: {s.error ? "fix the errors and upload the file again." : "the file matches your catalog."}</p>
            ) : null}
            {j.status === "done" ? <Alert variant="success">Import finished.</Alert> : null}
            {apply.error ? <Alert variant="destructive">{errText(apply.error)}</Alert> : null}
            <div className="flex items-center gap-2">
              <label htmlFor="import-filter" className="text-muted-foreground">Show</label>
              <Select id="import-filter" value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
                <option value="changes">Changes and errors</option>
                <option value="error">Errors only</option>
                <option value="all">Everything</option>
              </Select>
            </div>
            {rows.length ? (
              <Table aria-label="Import results">
                <THead><tr><TH>Product</TH><TH>Rows</TH><TH>Result</TH><TH>Details</TH></tr></THead>
                <tbody>
                  {rows.slice(0, 500).map((r) => (
                    <tr key={`${r.handle}-${r.rows[0]}`}>
                      <TD>{r.name || r.handle}<span className="block text-xs text-muted-foreground">{r.handle}</span></TD>
                      <TD className="text-xs">{r.rows.length > 3 ? `${r.rows[0]}–${r.rows[r.rows.length - 1]}` : r.rows.join(", ")}</TD>
                      <TD><Badge tone={r.action === "error" ? "danger" : r.action === "unchanged" ? "neutral" : "success"}>{ACTION_LABEL[r.action] ?? r.action}</Badge></TD>
                      <TD className="text-xs">
                        {r.errors.map((e, i) => (
                          <span key={i} className="block">Row {e.row}{e.column ? `, ${e.column}` : ""}: {e.message}</span>
                        ))}
                      </TD>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : <EmptyState>Nothing to show.</EmptyState>}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function RecentImports({ onOpen }: { onOpen: (id: string) => void }) {
  const list = useQuery({ queryKey: LIST_KEY, queryFn: async ({ signal }) => (await adminApi.catalogImportsList(undefined, { signal })).data });
  const jobs = list.data?.results ?? [];
  if (!jobs.length) return null;
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Recent imports</CardTitle></CardHeader>
      <CardContent>
        <Table aria-label="Recent imports">
          <THead><tr><TH>File</TH><TH>Uploaded</TH><TH>Status</TH><TH className="text-right">New</TH><TH className="text-right">Updated</TH><TH className="text-right">Errors</TH></tr></THead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id}>
                <TD><button type="button" className="underline" onClick={() => onOpen(j.id)}>{j.filename}</button></TD>
                <TD>{formatDateTime(j.created_at)}</TD>
                <TD>{STATUS_LABEL[j.status] ?? j.status}</TD>
                <TD className="text-right">{j.summary.create ?? 0}</TD>
                <TD className="text-right">{j.summary.update ?? 0}</TD>
                <TD className="text-right">{j.summary.error ?? 0}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      </CardContent>
    </Card>
  );
}
