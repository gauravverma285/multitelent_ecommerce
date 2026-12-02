import { TemplatePreviewScreen } from "@/features/builder/templates-screen";

export const metadata = { title: "Template preview" };

export default async function Page({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  return <TemplatePreviewScreen code={code} />;
}
