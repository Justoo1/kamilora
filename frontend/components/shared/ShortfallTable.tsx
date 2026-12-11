/**
 * The figures of a "less than asked" prompt: what was asked, what there is,
 * what is missing. Shared by the backorder prompt on a transfer and the
 * short-of-stock prompt on a supply approval (2026-10-21), so the two read the
 * same way.
 *
 * The first `textColumns` columns are names, left-aligned; the rest are
 * figures, right-aligned, and the last of them — the shortfall, the number the
 * choice is about — stands out.
 */
export function ShortfallTable({
  labels,
  rows,
  textColumns = 1,
}: {
  labels: string[];
  rows: { key: string; cells: React.ReactNode[] }[];
  textColumns?: number;
}) {
  const last = labels.length - 1;
  return (
    <div className="rounded-lg border border-border overflow-hidden">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/40">
            {labels.map((label, i) => (
              <th
                key={`${i}-${label}`}
                className={`${i < textColumns ? "text-left" : "text-right"} px-3 py-2 text-[13px] font-normal text-muted-foreground`}
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b border-border last:border-0">
              {row.cells.map((cell, i) => (
                <td
                  key={i}
                  className={
                    i < textColumns
                      ? "px-3 py-2 text-foreground"
                      : i === last
                        ? "px-3 py-2 text-right tabular-nums font-medium text-foreground"
                        : "px-3 py-2 text-right tabular-nums text-muted-foreground"
                  }
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
