import { AuditLogPage } from "@/features/audit/audit-log";

export const metadata = { title: "Audit log" };

export default function Page() {
  return <AuditLogPage surface="console" />;
}
