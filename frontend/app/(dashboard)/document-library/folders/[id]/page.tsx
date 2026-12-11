import { FolderSettingsContent } from "../../components/FolderSettingsContent";

export default async function FolderSettingsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <FolderSettingsContent id={id} />;
}
