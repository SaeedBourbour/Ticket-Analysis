import { requireAdmin } from "@/lib/auth-guard";
import { AdminChrome } from "@/components/admin/AdminChrome";

export default async function AdminLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const session = await requireAdmin();

  return (
    <AdminChrome displayName={session.displayName} username={session.username}>
      {children}
    </AdminChrome>
  );
}
