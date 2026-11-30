import { PurchaseOrderScreen } from "@/features/inventory/purchasing-screens";

export const metadata = { title: "Purchase order" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <PurchaseOrderScreen id={id} />;
}
