import { type CatalogData, PageView, fontStylesheetUrl } from "@platform/sections";

import type { PublishedPage } from "@/lib/server-api";

/** Server-rendered builder page. Interactive sections hydrate as small client islands. */
export function BuilderPage({
  page,
  storeName,
  currency,
  catalog,
  policies = [],
}: {
  page: PublishedPage;
  storeName: string;
  currency: string;
  catalog: CatalogData;
  policies?: { kind: string; title: string }[];
}) {
  const fonts = fontStylesheetUrl(page.theme);
  return (
    <>
      {fonts ? <link rel="stylesheet" href={fonts} precedence="default" /> : null}
      <PageView
        content={page.content}
        theme={page.theme}
        ctx={{ storeName, editing: false, newsletterEndpoint: "/api/v1/store/newsletter", currency, catalog, policies }}
      />
    </>
  );
}
