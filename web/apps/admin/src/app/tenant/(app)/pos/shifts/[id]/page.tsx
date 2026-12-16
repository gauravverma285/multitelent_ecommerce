import { ShiftScreen } from "@/features/pos/shift-screens";

export const metadata = { title: "Shift" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ShiftScreen id={id} />;
}
