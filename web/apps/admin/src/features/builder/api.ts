"use client";

import * as adminApi from "@platform/api-client/admin";
import type { PageContent, Theme } from "@platform/sections";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { BuilderSchema } from "./model";

const P = "/api/v1/admin/builder";

export type PageSummary = adminApi.PageList;
export type PageDetail = adminApi.PageDetail;
export type Version = adminApi.Version;
export type MediaItem = adminApi.Media;

export function useBuilderSchema() {
  return useQuery({
    queryKey: [`${P}/schema`],
    queryFn: async ({ signal }) => (await adminApi.builderSchemaRetrieve({ signal })).data as unknown as BuilderSchema,
    staleTime: 10 * 60_000,
  });
}

export function usePages() {
  return useQuery({
    queryKey: [`${P}/pages`],
    queryFn: async ({ signal }) => (await adminApi.builderPagesList({ signal })).data,
  });
}

export function usePage(id: string) {
  return useQuery({
    queryKey: [`${P}/pages/${id}`],
    queryFn: async ({ signal }) => (await adminApi.builderPagesRetrieve(id, { signal })).data,
    // The editor owns the draft once loaded; never refetch it from under the user.
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
}

export function useVersions(id: string) {
  return useQuery({
    queryKey: [`${P}/pages/${id}/versions`],
    queryFn: async ({ signal }) => (await adminApi.builderPagesVersionsList(id, { signal })).data,
  });
}

export function useTheme() {
  return useQuery({
    queryKey: [`${P}/theme`],
    queryFn: async ({ signal }) => (await adminApi.builderThemeRetrieve({ signal })).data,
  });
}

export function useTemplates() {
  return useQuery({
    queryKey: [`${P}/templates`],
    queryFn: async ({ signal }) => (await adminApi.builderTemplatesList({ signal })).data,
  });
}

export function useMedia() {
  return useQuery({
    queryKey: [`${P}/media`],
    queryFn: async ({ signal }) => (await adminApi.builderMediaList({ page_size: 100 }, { signal })).data,
  });
}

export function useBuilderMutations() {
  const qc = useQueryClient();
  const refreshList = () => qc.invalidateQueries({ queryKey: [`${P}/pages`] });
  const refreshPage = (id: string) => {
    void qc.invalidateQueries({ queryKey: [`${P}/pages/${id}/versions`] });
    void refreshList();
  };
  return {
    createPage: useMutation({
      mutationFn: async (v: { title: string; slug?: string; is_home?: boolean }) =>
        (await adminApi.builderPagesCreate({ title: v.title, slug: v.slug ?? "", is_home: v.is_home ?? false })).data,
      onSuccess: refreshList,
    }),
    saveDraft: useMutation({
      mutationFn: async (v: { id: string; content: PageContent; revision: number }) =>
        (await adminApi.builderPagesDraftUpdate(v.id, { content: v.content, revision: v.revision })).data,
    }),
    updateMeta: useMutation({
      mutationFn: async (v: { id: string; data: adminApi.PatchedPageMetaRequest }) =>
        (await adminApi.builderPagesPartialUpdate(v.id, v.data)).data,
      onSuccess: (_d, v) => refreshPage(v.id),
    }),
    publish: useMutation({
      mutationFn: async (v: { id: string; note?: string }) =>
        (await adminApi.builderPagesPublishCreate(v.id, { note: v.note ?? "" })).data,
      onSuccess: (_d, v) => refreshPage(v.id),
    }),
    schedule: useMutation({
      mutationFn: async (v: { id: string; publishAt: string; note?: string }) =>
        (await adminApi.builderPagesScheduleCreate(v.id, { publish_at: v.publishAt, note: v.note ?? "" })).data,
      onSuccess: (_d, v) => refreshPage(v.id),
    }),
    unpublish: useMutation({
      mutationFn: async (id: string) => (await adminApi.builderPagesUnpublishCreate(id)).data,
      onSuccess: (_d, id) => refreshPage(id),
    }),
    duplicate: useMutation({
      mutationFn: async (id: string) => (await adminApi.builderPagesDuplicateCreate(id)).data,
      onSuccess: refreshList,
    }),
    remove: useMutation({
      mutationFn: (id: string) => adminApi.builderPagesDestroy(id),
      onSuccess: refreshList,
    }),
    restore: useMutation({
      mutationFn: async (v: { id: string; versionId: string }) =>
        (await adminApi.builderPagesVersionsRestoreCreate(v.id, v.versionId)).data,
      onSuccess: (_d, v) => refreshPage(v.id),
    }),
    cancelSchedule: useMutation({
      mutationFn: async (v: { id: string; versionId: string }) =>
        (await adminApi.builderPagesVersionsCancelCreate(v.id, v.versionId)).data,
      onSuccess: (_d, v) => refreshPage(v.id),
    }),
    saveTheme: useMutation({
      mutationFn: async (draft: Theme) =>
        (await adminApi.builderThemeUpdate(draft as unknown as Record<string, unknown>)).data,
      onSuccess: () => qc.invalidateQueries({ queryKey: [`${P}/theme`] }),
    }),
    publishTheme: useMutation({
      mutationFn: async () => (await adminApi.builderThemePublishCreate()).data,
      onSuccess: () => qc.invalidateQueries({ queryKey: [`${P}/theme`] }),
    }),
    applyTemplate: useMutation({
      mutationFn: async (code: string) => (await adminApi.builderTemplatesApplyCreate({ code })).data,
      onSuccess: () => {
        void qc.invalidateQueries({ queryKey: [`${P}/theme`] });
        void qc.removeQueries({ predicate: (q) => String(q.queryKey[0]).startsWith(`${P}/pages/`) });
        void refreshList();
      },
    }),
    upload: useMutation({
      mutationFn: async (file: File) => (await adminApi.builderMediaCreate({ file })).data,
      onSuccess: () => qc.invalidateQueries({ queryKey: [`${P}/media`] }),
    }),
  };
}
