import { AccountsPanel } from "@/components/admin/AccountsPanel";
import { PageIntro } from "@/components/admin/PageIntro";
import { DirectoryManager } from "@/components/admin/DirectoryManager";

export default function AdminDirectoryPage() {
  return (
    <div className="space-y-6">
      <PageIntro title="directoryTitle" subtitle="directorySubtitle" />
      <DirectoryManager />
      <AccountsPanel />
    </div>
  );
}
