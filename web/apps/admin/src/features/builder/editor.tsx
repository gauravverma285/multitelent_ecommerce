"use client";

import {
  DndContext,
  type DragEndEvent,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ApiError } from "@platform/api-client/http";
import { type PageContent, PageView, type Section, fontStylesheetUrl } from "@platform/sections";
import { Alert, Badge, Button, Select, cn } from "@platform/ui";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime, fromLocalInput } from "@/lib/format";

import { type PageDetail, useBuilderMutations, useBuilderSchema, usePage, useTheme, useVersions } from "./api";
import { useCatalogPreview } from "./catalog-preview";
import { SettingsForm } from "./field-input";
import {
  type BuilderSchema,
  DEVICE_WIDTH,
  type SectionTypeDef,
  createBlock,
  createSection,
  duplicateSection,
  insertSection,
  isHidden,
  moveSection,
  removeSection,
  toggleHidden,
  updateSection,
} from "./model";

type Device = keyof typeof DEVICE_WIDTH;
type SaveState = "saved" | "unsaved" | "saving" | "error" | "conflict";

export function BuilderEditorPage() {
  const { id } = useParams<{ id: string }>();
  const schema = useBuilderSchema();
  const page = usePage(id);
  if (schema.isPending || page.isPending) return <p className="p-6 text-sm text-muted-foreground">Loading editor…</p>;
  if (schema.isError) return <Alert variant="destructive">{schema.error.message}</Alert>;
  if (page.isError) return <Alert variant="destructive">{page.error.message}</Alert>;
  return <Editor key={page.data.id} schema={schema.data} page={page.data} />;
}

function Editor({ schema, page }: { schema: BuilderSchema; page: PageDetail }) {
  const { me } = useSession();
  const canEdit = me.permissions.includes("builder.page.edit");
  const canPublish = me.permissions.includes("builder.page.publish");
  const theme = useTheme();
  const mut = useBuilderMutations();

  const [content, setContent] = useState<PageContent>(page.draft_content as unknown as PageContent);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [device, setDevice] = useState<Device>("desktop");
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [panel, setPanel] = useState<"outline" | "add">("outline");
  const [showVersions, setShowVersions] = useState(false);
  const revision = useRef(page.draft_revision);
  const dirty = useRef(false);
  const saving = useRef(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const types = useMemo(() => Object.fromEntries(schema.types.map((t) => [t.type, t])), [schema.types]);
  const selected = content.sections.find((s) => s.id === selectedId) ?? null;

  const change = useCallback(
    (next: PageContent) => {
      if (!canEdit) return;
      dirty.current = true;
      setSaveState("unsaved");
      setContent(next);
    },
    [canEdit],
  );

  // Autosave: debounced, one request at a time, optimistic-concurrency revision.
  const latest = useRef(content);
  useEffect(() => {
    latest.current = content;
  }, [content]);
  const save = useCallback(async () => {
    if (saving.current || !dirty.current) return;
    saving.current = true;
    dirty.current = false;
    setSaveState("saving");
    try {
      const res = await mut.saveDraft.mutateAsync({ id: page.id, content: latest.current, revision: revision.current });
      revision.current = res.revision;
      setSaveError(null);
      setSaveState(dirty.current ? "unsaved" : "saved");
    } catch (err) {
      dirty.current = true;
      if (err instanceof ApiError && err.code === "draft_conflict") {
        setSaveState("conflict");
      } else {
        setSaveState("error");
        const first = err instanceof ApiError ? Object.entries(err.fields)[0] : undefined;
        setSaveError(first ? `${first[0]}: ${first[1].join(" ")}` : err instanceof Error ? err.message : "Save failed");
      }
    } finally {
      saving.current = false;
    }
  }, [mut.saveDraft, page.id]);

  useEffect(() => {
    if (saveState !== "unsaved") return;
    const t = setTimeout(() => void save(), 900);
    return () => clearTimeout(t);
  }, [content, saveState, save]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty.current || saving.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  const publishNow = async () => {
    await save();
    if (dirty.current) return;
    await mut.publish.mutateAsync({ id: page.id }).catch(() => undefined);
  };

  const add = (t: SectionTypeDef) => {
    const section = createSection(t, schema);
    const index = selected ? content.sections.findIndex((s) => s.id === selected.id) + 1 : undefined;
    change(insertSection(content, section, index));
    setSelectedId(section.id);
    setPanel("outline");
  };

  const { catalog, currency } = useCatalogPreview(content);
  const fonts = fontStylesheetUrl(theme.data?.draft as never);

  return (
    <div className="grid h-[calc(100vh-3.5rem)] grid-rows-[auto_1fr] bg-muted/30">
      {fonts ? <link rel="stylesheet" href={fonts} precedence="default" /> : null}
      {/* Top bar */}
      <div className="flex flex-wrap items-center gap-3 border-b border-border bg-background px-4 py-2">
        <Link href="/builder" className="text-sm text-muted-foreground underline">
          ← Pages
        </Link>
        <strong className="text-sm">{page.title}</strong>
        <SaveBadge state={saveState} />
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Preview device" className="flex rounded-md border border-border">
            {(Object.keys(DEVICE_WIDTH) as Device[]).map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={device === d}
                className={cn("px-3 py-1.5 text-xs capitalize", device === d && "bg-primary text-primary-foreground")}
                onClick={() => setDevice(d)}
              >
                {d}
              </button>
            ))}
          </div>
          <Button size="sm" variant="outline" onClick={() => setShowVersions((v) => !v)}>
            Versions
          </Button>
          {canPublish ? (
            <Button size="sm" onClick={publishNow} disabled={mut.publish.isPending || saveState === "conflict"}>
              {mut.publish.isPending ? "Publishing…" : "Publish"}
            </Button>
          ) : null}
        </div>
      </div>

      <div className="grid min-h-0 grid-cols-[260px_1fr_320px]">
        {/* Left: outline / library */}
        <aside className="min-h-0 overflow-auto border-r border-border bg-background p-3">
          <div className="mb-3 flex gap-1">
            <Button size="sm" variant={panel === "outline" ? "default" : "ghost"} onClick={() => setPanel("outline")}>
              Sections
            </Button>
            {canEdit ? (
              <Button size="sm" variant={panel === "add" ? "default" : "ghost"} onClick={() => setPanel("add")}>
                + Add section
              </Button>
            ) : null}
          </div>
          {panel === "add" ? (
            <SectionLibrary types={schema.types} onAdd={add} />
          ) : (
            <Outline
              sections={content.sections}
              types={types}
              selectedId={selectedId}
              disabled={!canEdit}
              onSelect={setSelectedId}
              onMove={(a, o) => change(moveSection(content, a, o))}
              onDuplicate={(id) => {
                const r = duplicateSection(content, id);
                change(r.content);
                if (r.newId) setSelectedId(r.newId);
              }}
              onRemove={(id) => {
                change(removeSection(content, id));
                if (selectedId === id) setSelectedId(null);
              }}
              onToggleHidden={(id) => change(updateSection(content, id, toggleHidden))}
            />
          )}
        </aside>

        {/* Center: canvas */}
        <main className="min-h-0 overflow-auto p-6" aria-label="Page preview">
          {saveState === "conflict" ? (
            <Alert variant="destructive" className="mx-auto mb-4 max-w-3xl">
              This page was changed in another window. Copy any recent edits, then{" "}
              <button type="button" className="underline" onClick={() => window.location.reload()}>
                reload the latest version
              </button>
              .
            </Alert>
          ) : null}
          {mut.publish.error ? (
            <Alert variant="destructive" className="mx-auto mb-4 max-w-3xl">
              Not published:{" "}
              {mut.publish.error instanceof ApiError
                ? (Object.entries(mut.publish.error.fields).map(([k, v]) => `${k}: ${v.join(" ")}`)[0] ?? mut.publish.error.message)
                : "Something went wrong."}
            </Alert>
          ) : mut.publish.isSuccess ? (
            <Alert variant="success" className="mx-auto mb-4 max-w-3xl">
              Published. Your store now shows this version.
            </Alert>
          ) : null}
          {saveState === "error" && saveError ? (
            <Alert variant="destructive" className="mx-auto mb-4 max-w-3xl">
              Not saved: {saveError}
            </Alert>
          ) : null}
          <div
            className="mx-auto overflow-hidden rounded-lg border border-border bg-white shadow-sm transition-[width]"
            style={{ width: DEVICE_WIDTH[device], maxWidth: "100%" }}
            data-device={device}
          >
            {content.sections.length === 0 ? (
              <div className="grid h-64 place-items-center text-sm text-muted-foreground">
                This page is empty. Add a section from the left.
              </div>
            ) : null}
            <PageView
              content={content}
              theme={theme.data?.draft as never}
              ctx={{ storeName: me.tenant?.name ?? "Store", editing: true, catalog, currency }}
              wrap={(section, node) => (
                <div
                  role="button"
                  tabIndex={0}
                  aria-label={`Edit ${types[section.type]?.label ?? section.type}`}
                  aria-pressed={selectedId === section.id}
                  onClick={() => setSelectedId(section.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelectedId(section.id);
                    }
                  }}
                  className={cn(
                    "relative cursor-pointer -outline-offset-2 hover:outline-2 hover:outline-blue-300",
                    selectedId === section.id && "outline-2 outline-blue-600",
                    isHidden(section) && "opacity-40",
                  )}
                >
                  {selectedId === section.id ? (
                    <span className="absolute left-0 top-0 z-10 rounded-br bg-blue-600 px-2 py-0.5 text-xs text-white">
                      {types[section.type]?.label ?? section.type}
                    </span>
                  ) : null}
                  {node}
                </div>
              )}
            />
          </div>
        </main>

        {/* Right: settings */}
        <aside className="min-h-0 overflow-auto border-l border-border bg-background p-3">
          {showVersions ? (
            <VersionsPanel page={page} canPublish={canPublish} onRestored={(c, rev) => { setContent(c); revision.current = rev; dirty.current = false; setSaveState("saved"); }} />
          ) : selected ? (
            <SectionPanel
              key={selected.id}
              section={selected}
              type={types[selected.type]}
              schema={schema}
              disabled={!canEdit}
              onChange={(next) => change(updateSection(content, selected.id, () => next))}
            />
          ) : (
            <p className="text-sm text-muted-foreground">Select a section to edit its content and style.</p>
          )}
        </aside>
      </div>
    </div>
  );
}

function SaveBadge({ state }: { state: SaveState }) {
  const map: Record<SaveState, { label: string; tone: "neutral" | "success" | "warning" | "danger" | "info" }> = {
    saved: { label: "Draft saved", tone: "success" },
    unsaved: { label: "Unsaved changes", tone: "warning" },
    saving: { label: "Saving…", tone: "info" },
    error: { label: "Not saved", tone: "danger" },
    conflict: { label: "Edited elsewhere", tone: "danger" },
  };
  return (
    <span role="status" aria-live="polite">
      <Badge tone={map[state].tone}>{map[state].label}</Badge>
    </span>
  );
}

function SectionLibrary({ types, onAdd }: { types: SectionTypeDef[]; onAdd: (t: SectionTypeDef) => void }) {
  const groups = types.reduce<Record<string, SectionTypeDef[]>>((acc, t) => {
    (acc[t.category] ??= []).push(t);
    return acc;
  }, {});
  return (
    <div className="grid gap-4">
      {Object.entries(groups).map(([category, items]) => (
        <div key={category}>
          <p className="mb-1 text-xs font-medium uppercase text-muted-foreground">{category}</p>
          <div className="grid gap-1">
            {items.map((t) => (
              <button
                key={t.type}
                type="button"
                className="rounded-md border border-border px-3 py-2 text-left text-sm hover:bg-muted"
                title={t.description}
                onClick={() => onAdd(t)}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function Outline({
  sections,
  types,
  selectedId,
  disabled,
  onSelect,
  onMove,
  onDuplicate,
  onRemove,
  onToggleHidden,
}: {
  sections: Section[];
  types: Record<string, SectionTypeDef>;
  selectedId: string | null;
  disabled: boolean;
  onSelect: (id: string) => void;
  onMove: (activeId: string, overId: string) => void;
  onDuplicate: (id: string) => void;
  onRemove: (id: string) => void;
  onToggleHidden: (id: string) => void;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const onDragEnd = (e: DragEndEvent) => {
    if (e.over && e.active.id !== e.over.id) onMove(String(e.active.id), String(e.over.id));
  };
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={sections.map((s) => s.id)} strategy={verticalListSortingStrategy}>
        <ul className="grid gap-1" aria-label="Page sections">
          {sections.map((s) => (
            <OutlineItem
              key={s.id}
              section={s}
              label={types[s.type]?.label ?? s.type}
              selected={selectedId === s.id}
              disabled={disabled}
              onSelect={() => onSelect(s.id)}
              onDuplicate={() => onDuplicate(s.id)}
              onRemove={() => onRemove(s.id)}
              onToggleHidden={() => onToggleHidden(s.id)}
            />
          ))}
        </ul>
      </SortableContext>
    </DndContext>
  );
}

function OutlineItem({
  section,
  label,
  selected,
  disabled,
  onSelect,
  onDuplicate,
  onRemove,
  onToggleHidden,
}: {
  section: Section;
  label: string;
  selected: boolean;
  disabled: boolean;
  onSelect: () => void;
  onDuplicate: () => void;
  onRemove: () => void;
  onToggleHidden: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.id, disabled });
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn(
        "group flex items-center gap-1 rounded-md border border-border bg-background px-1 py-1 text-sm",
        selected && "border-blue-600 ring-1 ring-blue-600",
        isDragging && "z-10 shadow-lg",
      )}
    >
      {!disabled ? (
        <button type="button" className="cursor-grab px-1 text-muted-foreground" aria-label={`Drag ${label}`} {...attributes} {...listeners}>
          ⠿
        </button>
      ) : null}
      <button type="button" className={cn("flex-1 truncate text-left", isHidden(section) && "text-muted-foreground line-through")} onClick={onSelect}>
        {label}
      </button>
      {!disabled ? (
        <span className="flex opacity-60 group-hover:opacity-100">
          <button type="button" className="px-1" title="Show / hide" aria-label={`${isHidden(section) ? "Show" : "Hide"} ${label}`} onClick={onToggleHidden}>
            {isHidden(section) ? "◌" : "◉"}
          </button>
          <button type="button" className="px-1" title="Duplicate" aria-label={`Duplicate ${label}`} onClick={onDuplicate}>
            ⧉
          </button>
          <button type="button" className="px-1" title="Delete" aria-label={`Delete ${label}`} onClick={onRemove}>
            ✕
          </button>
        </span>
      ) : null}
    </li>
  );
}

function SectionPanel({
  section,
  type,
  schema,
  disabled,
  onChange,
}: {
  section: Section;
  type: SectionTypeDef | undefined;
  schema: BuilderSchema;
  disabled: boolean;
  onChange: (s: Section) => void;
}) {
  const [tab, setTab] = useState<"content" | "style" | "responsive" | "blocks">("content");
  if (!type) return <Alert>This section type is no longer available.</Alert>;
  type Tab = "content" | "style" | "responsive" | "blocks";
  const tabs: Tab[] = ["content", "style", "responsive", ...(type.blocks.length ? (["blocks"] as const) : [])];
  return (
    <fieldset disabled={disabled} className="grid gap-3">
      <div>
        <h2 className="font-semibold">{type.label}</h2>
        {type.description ? <p className="text-xs text-muted-foreground">{type.description}</p> : null}
      </div>
      <div role="tablist" className="flex flex-wrap gap-1">
        {tabs.map((t) => (
          <Button key={t} role="tab" aria-selected={tab === t} size="sm" variant={tab === t ? "default" : "ghost"} onClick={() => setTab(t)} className="capitalize">
            {t}
          </Button>
        ))}
      </div>
      {tab === "content" ? (
        <SettingsForm fields={type.fields} values={section.settings} idPrefix={`set-${section.id}`} onChange={(settings) => onChange({ ...section, settings })} />
      ) : null}
      {tab === "style" ? (
        <SettingsForm fields={schema.style_fields} values={section.style as Record<string, unknown>} idPrefix={`sty-${section.id}`} onChange={(style) => onChange({ ...section, style: style as Section["style"] })} />
      ) : null}
      {tab === "responsive" ? <ResponsivePanel section={section} schema={schema} onChange={onChange} /> : null}
      {tab === "blocks" ? <BlocksPanel section={section} type={type} onChange={onChange} /> : null}
    </fieldset>
  );
}

function ResponsivePanel({ section, schema, onChange }: { section: Section; schema: BuilderSchema; onChange: (s: Section) => void }) {
  return (
    <div className="grid gap-4">
      <p className="text-xs text-muted-foreground">Override spacing and alignment on smaller screens. Empty uses the desktop value.</p>
      {(["tablet", "mobile"] as const).map((device) => {
        const overrides = (section.responsive?.[device] ?? {}) as Record<string, string>;
        return (
          <div key={device} className="grid gap-2">
            <p className="text-sm font-medium capitalize">{device}</p>
            {schema.responsive_fields.map((f) => (
              <div key={f.name} className="grid gap-1">
                <label htmlFor={`rsp-${device}-${f.name}`} className="text-xs text-muted-foreground">{f.label}</label>
                <Select
                  id={`rsp-${device}-${f.name}`}
                  value={overrides[f.name] ?? ""}
                  onChange={(e) => {
                    const next = { ...overrides };
                    if (e.target.value) next[f.name] = e.target.value;
                    else delete next[f.name];
                    const responsive = { ...section.responsive, [device]: next };
                    if (!Object.keys(next).length) delete responsive[device];
                    onChange({ ...section, responsive });
                  }}
                >
                  <option value="">Same as desktop</option>
                  {(f.options ?? []).map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </Select>
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function BlocksPanel({ section, type, onChange }: { section: Section; type: SectionTypeDef; onChange: (s: Section) => void }) {
  const [newType, setNewType] = useState(type.blocks[0]?.type ?? "");
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const blockTypes = Object.fromEntries(type.blocks.map((b) => [b.type, b]));
  return (
    <div className="grid gap-3">
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragEnd={(e) => {
          if (!e.over || e.active.id === e.over.id) return;
          const from = section.blocks.findIndex((b) => b.id === e.active.id);
          const to = section.blocks.findIndex((b) => b.id === e.over!.id);
          onChange({ ...section, blocks: arrayMove(section.blocks, from, to) });
        }}
      >
        <SortableContext items={section.blocks.map((b) => b.id)} strategy={verticalListSortingStrategy}>
          <ul className="grid gap-2" aria-label="Blocks">
            {section.blocks.map((b) => (
              <BlockItem
                key={b.id}
                id={b.id}
                label={blockTypes[b.type]?.label ?? b.type}
                onRemove={() => onChange({ ...section, blocks: section.blocks.filter((x) => x.id !== b.id) })}
              >
                <SettingsForm
                  fields={blockTypes[b.type]?.fields ?? []}
                  values={b.settings}
                  idPrefix={`blk-${b.id}`}
                  onChange={(settings) => onChange({ ...section, blocks: section.blocks.map((x) => (x.id === b.id ? { ...x, settings } : x)) })}
                />
              </BlockItem>
            ))}
          </ul>
        </SortableContext>
      </DndContext>
      <div className="flex gap-2">
        <Select aria-label="Block type" value={newType} onChange={(e) => setNewType(e.target.value)}>
          {type.blocks.map((b) => (
            <option key={b.type} value={b.type}>{b.label}</option>
          ))}
        </Select>
        <Button
          type="button"
          size="sm"
          disabled={section.blocks.length >= type.max_blocks}
          onClick={() => {
            const bt = blockTypes[newType];
            if (bt) onChange({ ...section, blocks: [...section.blocks, createBlock(bt)] });
          }}
        >
          Add block
        </Button>
      </div>
    </div>
  );
}

function BlockItem({ id, label, onRemove, children }: { id: string; label: string; onRemove: () => void; children: React.ReactNode }) {
  const { attributes, listeners, setNodeRef, transform, transition } = useSortable({ id });
  return (
    <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} className="rounded-md border border-border bg-background">
      <details>
        <summary className="flex cursor-pointer items-center gap-2 px-2 py-1.5 text-sm">
          <span className="cursor-grab text-muted-foreground" aria-label={`Drag ${label}`} {...attributes} {...listeners}>⠿</span>
          <span className="flex-1">{label}</span>
          <button type="button" aria-label={`Remove ${label}`} onClick={(e) => { e.preventDefault(); onRemove(); }}>✕</button>
        </summary>
        <div className="p-2">{children}</div>
      </details>
    </li>
  );
}

function VersionsPanel({
  page,
  canPublish,
  onRestored,
}: {
  page: PageDetail;
  canPublish: boolean;
  onRestored: (content: PageContent, revision: number) => void;
}) {
  const versions = useVersions(page.id);
  const mut = useBuilderMutations();
  const [when, setWhen] = useState("");
  const err = mut.schedule.error ?? mut.restore.error ?? mut.cancelSchedule.error;
  return (
    <div className="grid gap-4">
      <h2 className="font-semibold">Versions</h2>
      {err ? <Alert variant="destructive">{err instanceof ApiError ? (Object.values(err.fields)[0]?.join(" ") ?? err.message) : "Failed"}</Alert> : null}
      {canPublish ? (
        <div className="grid gap-2 rounded-md border border-border p-2">
          <label htmlFor="schedule-at" className="text-xs font-medium">Schedule the current draft</label>
          <input id="schedule-at" type="datetime-local" className="h-9 rounded-md border border-input px-2 text-sm" value={when} onChange={(e) => setWhen(e.target.value)} />
          <Button size="sm" disabled={!when || mut.schedule.isPending}
            onClick={() => mut.schedule.mutateAsync({ id: page.id, publishAt: fromLocalInput(when)! }).then(() => setWhen(""), () => undefined)}>
            Schedule publish
          </Button>
        </div>
      ) : null}
      <ul className="grid gap-2">
        {(versions.data ?? []).map((v) => (
          <li key={v.id} className="rounded-md border border-border p-2 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span>
                v{v.number}{" "}
                <Badge tone={v.is_live ? "success" : v.kind === "scheduled" ? "info" : "neutral"}>
                  {v.is_live ? "live" : v.kind}
                </Badge>
              </span>
              <span className="flex gap-1">
                {v.kind === "scheduled" && canPublish ? (
                  <Button size="sm" variant="ghost" onClick={() => mut.cancelSchedule.mutate({ id: page.id, versionId: v.id })}>Cancel</Button>
                ) : null}
                <Button size="sm" variant="outline"
                  onClick={() => mut.restore.mutateAsync({ id: page.id, versionId: v.id }).then((p) => onRestored(p.draft_content as unknown as PageContent, p.draft_revision), () => undefined)}>
                  Restore to draft
                </Button>
              </span>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              {v.kind === "scheduled" ? `Publishes ${formatDateTime(v.scheduled_for)}` : formatDateTime(v.published_at ?? v.created_at)}
              {v.note ? ` · ${v.note}` : ""}
            </p>
          </li>
        ))}
        {versions.data && versions.data.length === 0 ? <p className="text-sm text-muted-foreground">Not published yet.</p> : null}
      </ul>
    </div>
  );
}
