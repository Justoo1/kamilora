import { Construction } from "lucide-react";

type Props = {
  title: string;
  description?: string;
  columns?: string[];
  rows?: string[][];
};

export function SrStubPage({ title, description, columns, rows }: Props) {
  const hasTable = columns && columns.length > 0;

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div>
          <h1 className="text-lg font-semibold text-foreground">{title}</h1>
          {description && (
            <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
          )}
        </div>
      </div>

      {/* Content */}
      {hasTable && rows && rows.length > 0 ? (
        <div className="overflow-x-auto flex-1">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                {columns!.map((col) => (
                  <th
                    key={col}
                    className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide"
                  >
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className="border-b border-border hover:bg-primary/[0.03] transition-colors">
                  {row.map((cell, j) => (
                    <td key={j} className="px-4 py-3 text-sm text-foreground">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center py-20">
          <div className="flex h-14 w-14 items-center justify-center rounded-full bg-muted">
            <Construction className="h-7 w-7 text-muted-foreground" />
          </div>
          <div>
            <p className="text-sm font-medium text-foreground">{title}</p>
            <p className="text-xs text-muted-foreground mt-1">
              This section is under construction and will be available soon.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
