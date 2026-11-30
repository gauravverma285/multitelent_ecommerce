"use client";

import { Alert, Button } from "@platform/ui";
import { useRef, useState } from "react";

import { type MediaItem, useBuilderMutations, useMedia } from "./api";

/** Image field: shows the current image, opens the media library, uploads new images. */
export function ImageField({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (url: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="grid gap-2">
      {value ? (
        // eslint-disable-next-line @next/next/no-img-element -- tenant media, any host
        <img src={value} alt="" className="h-24 w-full rounded-md border border-border object-cover" />
      ) : (
        <div className="grid h-24 place-items-center rounded-md border border-dashed border-border text-xs text-muted-foreground">
          No image
        </div>
      )}
      <div className="flex gap-2">
        <Button id={id} type="button" size="sm" variant="outline" onClick={() => setOpen(true)}>
          {value ? "Change" : "Choose image"}
        </Button>
        {value ? (
          <Button type="button" size="sm" variant="ghost" onClick={() => onChange("")}>
            Remove
          </Button>
        ) : null}
      </div>
      {open ? (
        <MediaLibrary
          onClose={() => setOpen(false)}
          onPick={(item) => {
            onChange(item.url);
            setOpen(false);
          }}
        />
      ) : null}
    </div>
  );
}

/** Media library dialog: pick an existing image or upload one. Shared with the catalog. */
export function MediaLibrary({ onClose, onPick }: { onClose: () => void; onPick: (item: MediaItem) => void }) {
  const media = useMedia();
  const { upload } = useBuilderMutations();
  const input = useRef<HTMLInputElement>(null);
  return (
    <div role="dialog" aria-modal="true" aria-label="Media library" className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4">
      <div className="grid max-h-[80vh] w-full max-w-3xl gap-4 overflow-auto rounded-lg bg-background p-5 shadow-xl">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Media library</h2>
          <div className="flex gap-2">
            <input
              ref={input}
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif"
              className="hidden"
              aria-label="Upload image"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) await upload.mutateAsync(file).then((m) => onPick(m), () => undefined);
              }}
            />
            <Button size="sm" onClick={() => input.current?.click()} disabled={upload.isPending}>
              {upload.isPending ? "Uploading…" : "Upload image"}
            </Button>
            <Button size="sm" variant="ghost" onClick={onClose}>
              Close
            </Button>
          </div>
        </div>
        <p className="text-xs text-muted-foreground">JPEG, PNG, WebP or GIF up to 5 MB.</p>
        {upload.error ? <Alert variant="destructive">{upload.error.message}</Alert> : null}
        <div className="grid grid-cols-3 gap-3 md:grid-cols-4">
          {(media.data?.results ?? []).map((m) => (
            <button
              key={m.id}
              type="button"
              className="overflow-hidden rounded-md border border-border text-left hover:ring-2 hover:ring-ring"
              onClick={() => onPick(m)}
            >
              {/* eslint-disable-next-line @next/next/no-img-element -- tenant media */}
              <img src={m.url} alt={m.original_name} className="aspect-square w-full object-cover" />
              <span className="block truncate px-2 py-1 text-xs">{m.original_name}</span>
            </button>
          ))}
        </div>
        {media.data && media.data.results.length === 0 ? (
          <p className="text-sm text-muted-foreground">No images yet. Upload one to get started.</p>
        ) : null}
      </div>
    </div>
  );
}
