import { DeleteAccountView } from "@/features/auth/delete-account-view";

// Linked from the app-store listings as the account-deletion page, so it works signed out too.
export const metadata = { title: "Delete your account", robots: { index: false } };

export default function Page() {
  return <DeleteAccountView />;
}
