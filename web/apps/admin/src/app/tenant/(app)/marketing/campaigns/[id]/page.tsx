import { CampaignScreen } from "@/features/marketing/campaigns";

export const metadata = { title: "Campaign" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CampaignScreen id={id} />;
}
