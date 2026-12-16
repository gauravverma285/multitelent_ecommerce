import { CountSheetScreen } from "@/features/inventory/count-sheets";

export const metadata = { title: "Count sheet" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CountSheetScreen id={id} />;
}
