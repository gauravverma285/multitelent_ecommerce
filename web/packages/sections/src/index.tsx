import type { ComponentType, ReactNode } from "react";

import { CategoryGrid, ProductCarousel, ProductList } from "./components/catalog";
import { ImageSlider, Newsletter } from "./components/interactive";
import {
  AnnouncementBar,
  BentoGrid,
  BrandLogos,
  Columns,
  Footer,
  Header,
  HeroBanner,
  Navigation,
  PromotionalBanner,
  RichText,
  type SectionProps,
  Testimonials,
  VideoSection,
} from "./components/static-sections";
import { sectionStyle } from "./style";
import { themeLook, themeVars } from "./theme";
import type { PageContent, RenderContext, Section, Theme } from "./types";

export * from "./types";
export { DEFAULT_THEME, FONTS, contrastText, fontStylesheetUrl, safeColor, themeLook, themeVars, type Look } from "./theme";
export { safeHref, safeImage, safeSrcset, sectionStyle } from "./style";
export { ProductCard, formatPrice, priceLabel } from "./components/catalog";
export { catalogQueries, pickedSlugs, type CatalogQuery } from "./catalog-queries";
export { PolicyInline, PolicyText, parsePolicyText, type PolicyBlock } from "./policy-text";

/** Section type -> renderer. Must cover every type registered in apps/builder/sections.py. */
export const RENDERERS: Record<string, ComponentType<SectionProps>> = {
  announcement_bar: AnnouncementBar,
  header: Header,
  navigation: Navigation,
  hero_banner: HeroBanner,
  image_slider: ImageSlider,
  category_grid: CategoryGrid,
  featured_products: ProductList,
  best_sellers: ProductList,
  new_arrivals: ProductList,
  promotional_banner: PromotionalBanner,
  product_carousel: ProductCarousel,
  video: VideoSection,
  testimonials: Testimonials,
  brand_logos: BrandLogos,
  newsletter: Newsletter,
  footer: Footer,
  rich_text: RichText,
  columns: Columns,
  bento_grid: BentoGrid,
};

export function SectionView({ section, ctx }: { section: Section; ctx: RenderContext }) {
  const Renderer = RENDERERS[section.type];
  if (!Renderer) return null; // unknown types (e.g. newer than this client) are skipped
  const { className, style } = sectionStyle(section, ctx.editing);
  return (
    <section className={className} style={style} data-section-id={section.id} data-section-type={section.type}>
      <Renderer settings={section.settings ?? {}} blocks={section.blocks ?? []} ctx={ctx} sectionId={section.id} sectionType={section.type} />
    </section>
  );
}

/**
 * Renders a page. ``wrap`` lets the builder put selection / drag handles around each
 * section without the renderer knowing about the editor.
 */
export function PageView({
  content,
  theme,
  ctx,
  wrap,
}: {
  content: PageContent;
  theme?: Partial<Theme>;
  ctx: RenderContext;
  wrap?: (section: Section, node: ReactNode) => ReactNode;
}) {
  return (
    <div className="cp-page" style={themeVars(theme)} data-cp-look={themeLook(theme)}>
      {content.sections.map((section) => {
        const node = <SectionView key={section.id} section={section} ctx={ctx} />;
        return wrap ? <div key={section.id}>{wrap(section, node)}</div> : node;
      })}
    </div>
  );
}
