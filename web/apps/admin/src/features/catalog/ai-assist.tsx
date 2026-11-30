"use client";

import * as adminApi from "@platform/api-client/admin";
import { Alert, Button } from "@platform/ui";
import { useMutation, useQuery } from "@tanstack/react-query";

/** Draft product copy with the AI assistant (module "ai"). Staff choose what to use; nothing is
 * saved until they save the product. Hidden when the module is off. */
export function AiAssist({ productId, dirty, onUse }: {
  productId: string | null;
  dirty: boolean;
  onUse: (field: "description" | "seo_title" | "seo_description", value: string) => void;
}) {
  const status = useQuery({ queryKey: ["/api/v1/admin/ai/status"], queryFn: async ({ signal }) => (await adminApi.aiStatusRetrieve({ signal })).data, retry: false });
  const draft = useMutation({ mutationFn: async () => (await adminApi.aiProductCopyCreate({ product: productId! })).data });
  const s = status.data;
  if (!s?.enabled) return null;
  if (!s.configured) return <p className="text-xs text-muted-foreground">AI assistant: not set up on this platform yet.</p>;
  if (!productId) return <p className="text-xs text-muted-foreground">Save the product to draft its copy with the AI assistant.</p>;
  const left = Math.max(0, s.daily_limit - s.used_today);
  const d = draft.data;
  return (
    <div className="grid gap-2 rounded-md border border-dashed border-border p-3 text-sm" aria-label="AI assistant">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" disabled={draft.isPending || left === 0} onClick={() => draft.mutate()}>
          {draft.isPending ? "Drafting…" : d ? "Draft again" : "Draft with AI"}
        </Button>
        <span className="text-xs text-muted-foreground">
          Uses the saved name, category and attributes{dirty ? " (save first to include your latest changes)" : ""}. {left} left today.
        </span>
      </div>
      {draft.error ? <Alert variant="destructive">{(draft.error as Error).message}</Alert> : null}
      {d ? (
        <div className="grid gap-3">
          <p className="text-xs text-muted-foreground">Suggestions. Check every fact before using them.</p>
          {([["description", "Description"], ["seo_title", "SEO title"], ["seo_description", "SEO description"]] as const).map(([k, label]) => (
            <div key={k} className="grid gap-1">
              <p className="text-xs font-medium">{label}</p>
              <p className="whitespace-pre-line rounded bg-muted/50 p-2" data-testid={`ai-${k}`}>{d[k]}</p>
              <Button type="button" size="sm" variant="outline" className="justify-self-start" onClick={() => onUse(k, d[k])}>Use {label.toLowerCase()}</Button>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
