import { OrdersView } from "@/features/cart/orders-view";

export const metadata = { title: "Orders", robots: { index: false } };

export default function Page() {
  return <OrdersView />;
}
