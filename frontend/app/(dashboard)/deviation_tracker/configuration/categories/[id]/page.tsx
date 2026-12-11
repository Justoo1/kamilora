import { CategoryDetailContent } from "../../../components/CategoryDetailContent";

export default async function CategoryDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <CategoryDetailContent categoryId={id} />;
}
