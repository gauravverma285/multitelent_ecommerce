import { AddressesView } from "@/features/account/addresses-view";

export const metadata = { title: "Addresses", robots: { index: false } };

export default function Page() {
  return <AddressesView />;
}
