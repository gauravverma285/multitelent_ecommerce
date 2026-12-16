import { RecentlyViewedView } from "@/features/catalog/recently-viewed";

export const metadata = { title: "Recently viewed", robots: { index: false } };

export default function Page() {
  return <RecentlyViewedView />;
}
