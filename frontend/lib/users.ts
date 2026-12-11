import { apiClient } from "./api-client";

type PageResponse<T> = {
  items?: T[];
  total?: number;
  page?: number;
  size?: number;
  pages?: number;
};

// fastapi-pagination caps `size` at 100 per request.
const PAGE_SIZE = 100;

/**
 * Fetch every user in the company across all pages of `/users/all`.
 *
 * The endpoint is paginated (default page size 50, max 100), but the settings
 * Users and Groups screens search, count and map group membership on the client,
 * so a partial first page silently hides everyone past the 50th email
 * alphabetically — they can't be found by search and the totals undercount.
 * Same failure `fetchAllSecurityGroups` fixed for groups.
 */
export async function fetchAllUsers<T>(): Promise<T[]> {
  const first = await apiClient.get<PageResponse<T>>(
    `/users/all?size=${PAGE_SIZE}&page=1`,
  );
  const items = [...(first.items ?? [])];
  const pages = first.pages ?? 1;

  for (let page = 2; page <= pages; page++) {
    const next = await apiClient.get<PageResponse<T>>(
      `/users/all?size=${PAGE_SIZE}&page=${page}`,
    );
    items.push(...(next.items ?? []));
  }

  return items;
}
