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
 * Fetch every security group across all pages of `/security_groups/groups`.
 *
 * The endpoint is paginated (default page size 50, max 100), but the settings
 * UIs need the *complete* set — they group by app and map user assignments, so
 * a partial first page silently hides groups (the HR Training/Time-Off roles,
 * which sort past the 50th group alphabetically, were vanishing this way).
 *
 * The group count is effectively unbounded — one per role × module, growing as
 * apps are added, plus any admin-created custom groups — so we page through
 * rather than assume everything fits in one response.
 */
export async function fetchAllSecurityGroups<T>(): Promise<T[]> {
  const first = await apiClient.get<PageResponse<T>>(
    `/security_groups/groups?size=${PAGE_SIZE}&page=1`,
  );
  const items = [...(first.items ?? [])];
  const pages = first.pages ?? 1;

  for (let page = 2; page <= pages; page++) {
    const next = await apiClient.get<PageResponse<T>>(
      `/security_groups/groups?size=${PAGE_SIZE}&page=${page}`,
    );
    items.push(...(next.items ?? []));
  }

  return items;
}
