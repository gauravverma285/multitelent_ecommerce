import { StockCardScreen } from "@/features/inventory/stock-screens";

export const metadata = { title: "Stock card" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <StockCardScreen variantId={id} />;
}
