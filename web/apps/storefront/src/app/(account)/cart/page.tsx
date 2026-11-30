import { CartView } from "@/features/cart/cart-view";

export const metadata = { title: "Cart", robots: { index: false } };

export default function Page() {
  return <CartView />;
}
