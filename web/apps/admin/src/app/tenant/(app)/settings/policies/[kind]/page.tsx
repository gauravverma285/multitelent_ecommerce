import { PolicyEditScreen } from "@/features/store/policies-screen";

export const metadata = { title: "Edit policy" };

export default async function Page({ params }: { params: Promise<{ kind: string }> }) {
  const { kind } = await params;
  return <PolicyEditScreen kind={kind} />;
}
