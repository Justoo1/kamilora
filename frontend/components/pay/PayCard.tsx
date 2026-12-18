/**
 * The frame of the public payment pages: the school's name and logo, a
 * title, and the content, on a plain card. No app chrome, no sign-in.
 */

export function PayCard({
  school,
  logo,
  title,
  children,
}: {
  school?: string;
  logo?: string | null;
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <main className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-sm">
      {(school || logo) && (
        <div className="mb-4 flex items-center gap-3">
          {logo && (
            // eslint-disable-next-line @next/next/no-img-element -- the school's own uploaded logo, any host
            <img src={logo} alt="" className="size-10 rounded object-contain" />
          )}
          {school && <p className="truncate text-sm font-medium text-muted-foreground" title={school}>{school}</p>}
        </div>
      )}
      {title && <h1 className="mb-4 text-xl font-semibold text-foreground">{title}</h1>}
      {children}
    </main>
  );
}
