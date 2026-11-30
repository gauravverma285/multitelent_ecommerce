import { WishlistView } from "@/features/account/wishlist-view";

export const metadata = { title: "Wishlist", robots: { index: false } };

export default function Page() {
  return <WishlistView />;
}
