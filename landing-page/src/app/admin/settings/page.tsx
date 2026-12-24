import { getSettings } from "@/lib/settings";
import { PageIntro } from "@/components/admin/PageIntro";
import { SettingsForm } from "@/components/admin/SettingsForm";

export default async function AdminSettingsPage() {
  const settings = await getSettings();

  return (
    <div className="space-y-6">
      <PageIntro title="settingsTitle" subtitle="settingsSubtitle" />
      <SettingsForm initial={settings} />
    </div>
  );
}
