/** Mirrors the backend content model (apps/builder/content.py). Validated server-side. */
export type Device = "desktop" | "tablet" | "mobile";
export type Spacing = "none" | "sm" | "md" | "lg" | "xl";
export type Align = "left" | "center" | "right";

export interface SectionStyle {
  background_color?: string;
  background_image?: string;
  text_color?: string;
  padding_top?: Spacing;
  padding_bottom?: Spacing;
  align?: Align;
  width?: "narrow" | "wide" | "full";
  radius?: "none" | "sm" | "md" | "lg";
  border_width?: number;
  border_color?: string;
  heading_size?: "sm" | "md" | "lg" | "xl";
  font?: "theme" | "serif" | "sans" | "mono";
  button_style?: "solid" | "outline";
  hide_on?: Device[];
}

export interface ResponsiveOverrides {
  padding_top?: Spacing;
  padding_bottom?: Spacing;
  align?: Align;
}

export interface Block {
  id: string;
  type: string;
  settings: Record<string, unknown>;
}

export interface Section {
  id: string;
  type: string;
  version: number;
  settings: Record<string, unknown>;
  style: SectionStyle;
  responsive: { tablet?: ResponsiveOverrides; mobile?: ResponsiveOverrides };
  blocks: Block[];
}

export interface PageContent {
  sections: Section[];
}

export interface Theme {
  primary: string;
  secondary: string;
  background: string;
  text: string;
  heading_font: string;
  body_font: string;
  radius: "none" | "sm" | "md" | "lg";
  button_style: "solid" | "outline" | "pill";
  /** Template 9: "artisan" switches on the soft editorial styles (sections.css). */
  look?: "classic" | "artisan";
  logo?: string;
  favicon?: string;
}

export type Availability = "in_stock" | "low_stock" | "out_of_stock";

/** Public product card (GET /api/v1/store/catalog/products). */
export interface ProductCardData {
  id: string;
  name: string;
  slug: string;
  brand?: string;
  price_min: string | null;
  price_max: string | null;
  compare_at_price: string | null;
  image_url: string | null;
  /** Smaller WebP copies for `srcset` (Phase 16); empty until built. */
  image_srcset?: string;
  availability: Availability;
  /** Live automatic promotion (Phase 10 flash sale): discount applied in the cart. */
  promotion?: { label: string; ends_at: string | null } | null;
}

export interface CategoryCardData {
  id: string;
  name: string;
  slug: string;
  parent: string | null;
  image_url: string | null;
}

/** Catalog data for the page's catalog sections, keyed by section id. */
export interface CatalogData {
  products: Record<string, ProductCardData[]>;
  categories: CategoryCardData[];
}

/** What the renderer needs to know about where it is running. */
export interface RenderContext {
  storeName: string;
  /** True inside the builder: no hiding, inert links/forms, placeholders shown. */
  editing: boolean;
  /** Where the newsletter form posts (storefront only). */
  newsletterEndpoint?: string;
  /** ISO currency for prices (store default). */
  currency?: string;
  catalog?: CatalogData;
  productHref?: (slug: string) => string;
  categoryHref?: (slug: string) => string;
  /** Published store policies (terms, privacy, ...), linked from the footer. */
  policies?: { kind: string; title: string }[];
  /** Live cart item count, shown by the header's cart link (storefront only; a client node). */
  cartCount?: import("react").ReactNode;
  /** Shown under each product card, outside its link (storefront only: the Compare box). */
  cardAction?: (product: ProductCardData) => import("react").ReactNode;
}
