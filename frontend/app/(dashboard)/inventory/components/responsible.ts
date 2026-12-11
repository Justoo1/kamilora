import type { UserSummary } from "@/lib/sop-tracker";

export interface ResponsibleOption {
  id: string;
  label: string;
}

/**
 * The people a transfer can be made answerable to.
 *
 * Everyone is shown under their own name, with their email as the fallback for
 * an account that has none — no decoration, including for whoever is signed in.
 * Which of them is *selected* is what carries the default (Odoo's `user_id …
 * default=lambda self: self.env.user`), so the label does not need to say it.
 *
 * Sorted by the name each is shown under rather than by whatever order the
 * users endpoint returned, so the list reads the same way twice.
 */
export function responsibleOptions(users: UserSummary[]): ResponsibleOption[] {
  return users
    .map((u) => ({ id: u.id, label: u.full_name || u.email }))
    .sort((a, b) => a.label.localeCompare(b.label));
}
