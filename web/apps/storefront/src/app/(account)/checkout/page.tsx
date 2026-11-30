import { CheckoutView } from "@/features/cart/checkout-view";

export const metadata = { title: "Checkout", robots: { index: false } };

export default function Page() {
  return <CheckoutView />;
}
