import { type CatalogData, PageView, type ProductCardData, fontStylesheetUrl } from "@platform/sections";

import { CartCount } from "@/components/cart-count";
import { CompareToggle } from "@/features/catalog/compare";
import type { PublishedPage } from "@/lib/server-api";

const compareBox = (p: ProductCardData) => <CompareToggle id={p.id} name={p.name} compact />;

/** Server-rendered builder page. Interactive sections hydrate as small client islands. */
export function BuilderPage({
  page,
  storeName,
  currency,
  catalog,
  policies = [],
  compare = false,
}: {
  page: PublishedPage;
  storeName: string;
  currency: string;
  catalog: CatalogData;
  policies?: { kind: string; title: string }[];
  /** The store runs product comparison: a Compare box under each product card. */
  compare?: boolean;
}) {
  const fonts = fontStylesheetUrl(page.theme);
  return (
    <>
      {fonts ? <link rel="stylesheet" href={fonts} precedence="default" /> : null}
      <PageView
        content={page.content}
        theme={page.theme}
        ctx={{
          storeName,
          editing: false,
          newsletterEndpoint: "/api/v1/store/newsletter",
          currency,
          catalog,
          policies,
          // Template 9 (artisan look) shows a live count on the header's cart link; the classic
          // look keeps its header exactly as before.
          cartCount: page.theme?.look === "artisan" ? <CartCount /> : undefined,
          cardAction: compare ? compareBox : undefined,
        }}
      />
    </>
  );
}
