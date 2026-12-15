"use client";

/**
 * The form as a visitor sees it, drawn with the site's own colours and fonts
 * from the same component the public site uses. It never sends anything.
 */

import { useQuery } from "@tanstack/react-query";

import { SiteFrame } from "@/components/website/blocks/SiteChrome";
import { SiteForm } from "@/components/website/blocks/SiteForm";
import { queryKeys } from "@/lib/query-keys";
import { fetchPreview, type PublicForm } from "@/lib/website";

export function FormPreview({ form, successMessage }: { form: PublicForm; successMessage: string }) {
  const { data: preview, error } = useQuery({
    queryKey: queryKeys.website.preview(),
    queryFn: fetchPreview,
  });

  return (
    <section aria-label="Preview">
      <h2 className="mb-1 text-sm font-semibold text-foreground">Preview</h2>
      <p className="mb-3 text-[13px] text-muted-foreground">
        How visitors see the form. You can try it: nothing is sent from here.
      </p>
      {error ? (
        <p className="rounded-lg border border-border px-4 py-6 text-[13px] text-muted-foreground">
          The preview couldn&apos;t be loaded. You can still edit and save the form.
        </p>
      ) : !preview ? (
        <p className="rounded-lg border border-border px-4 py-6 text-[13px] text-muted-foreground">Loading the preview…</p>
      ) : form.fields.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-[13px] text-muted-foreground">
          Add a question to see the form.
        </p>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border">
          <SiteFrame site={preview.site}>
            <div className="ws-section" data-bg="none">
              <div className="ws-inner">
                <SiteForm form={form} path="/" preview turnstileSiteKey={null} />
              </div>
            </div>
          </SiteFrame>
        </div>
      )}
      <div className="mt-4 rounded-lg border border-border px-4 py-3">
        <p className="text-xs text-muted-foreground">After sending, visitors read:</p>
        <p className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">
          {successMessage.trim() || <span className="text-muted-foreground">Nothing yet</span>}
        </p>
      </div>
    </section>
  );
}
