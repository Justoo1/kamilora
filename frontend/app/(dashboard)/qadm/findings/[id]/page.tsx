import { FindingRedirectContent } from "../../components/FindingRedirectContent";

/** Old finding URL (bookmarks, a CAPA's source link): forwards to the
 *  finding's place under its audit. */
export default async function FindingRedirectPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <FindingRedirectContent findingId={id} />;
}
