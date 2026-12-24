import { requireUser } from "@/lib/auth-guard";
import { PortalShell } from "@/components/portal/PortalShell";

export default async function HomePage() {
  const session = await requireUser();

  return (
    <PortalShell
      username={session.username}
      displayName={session.displayName}
      isAdmin={session.isAdmin}
    />
  );
}
