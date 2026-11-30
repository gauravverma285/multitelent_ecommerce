import { CouponEditScreen } from "@/features/marketing/marketing-screens";

export const metadata = { title: "Coupon" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CouponEditScreen id={id} />;
}
