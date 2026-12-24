import { PageIntro } from "@/components/admin/PageIntro";
import { AccessManager } from "@/components/admin/AccessManager";

export default function AdminAccessPage() {
  return (
    <div className="space-y-6">
      <PageIntro title="accessTitle" subtitle="accessSubtitle" />
      <AccessManager />
    </div>
  );
}
