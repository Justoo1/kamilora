"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  ExternalLink,
  Loader2,
  Trash2,
  Upload,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-client";
import {
  fetchAppGuidePdf,
  getAppGuide,
  removeAppGuide,
  uploadAppGuide,
} from "@/lib/app-guides";
import { queryKeys } from "@/lib/query-keys";
import { Button } from "@/components/ui/button";

type ViewState = "loading" | "opened" | "missing" | "error";

/** Generic "one PDF user guide per app" page — any module wires this up by
 *  passing its own `appName`/`appLabel` and whether the current user may
 *  manage (upload/replace/remove) that app's guide. Viewing is open to any
 *  authenticated user; management is gated by the caller. */
export function AppUserGuidePage({
  appName,
  appLabel,
  canManage,
}: {
  appName: string;
  appLabel: string;
  canManage: boolean;
}) {
  const qc = useQueryClient();
  const [viewState, setViewState] = useState<ViewState>("loading");
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Metadata drives the "Current: ..." line and the Upload/Replace label —
  // only needed for admins; viewers just open the PDF directly below.
  const { data: meta } = useQuery({
    queryKey: queryKeys.appGuides.detail(appName),
    queryFn: () => getAppGuide(appName),
    enabled: canManage,
    staleTime: 30 * 1000,
  });

  // No setState at the top of this function — it's called directly from the
  // mount effect below, and a synchronous setState there is what
  // react-hooks/set-state-in-effect flags. `retryOpen` (used by the
  // "Open again"/"Try again" buttons) is the one that resets to "loading".
  function openGuide() {
    fetchAppGuidePdf(appName)
      .then((blob) => {
        window.open(URL.createObjectURL(blob), "_blank", "noopener");
        setViewState("opened");
      })
      .catch((err) =>
        setViewState(err instanceof ApiError && err.status === 404 ? "missing" : "error"),
      );
  }

  function retryOpen() {
    setViewState("loading");
    openGuide();
  }

  useEffect(() => {
    openGuide();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appName]);

  const {
    mutate: upload,
    isPending: uploading,
    error: uploadError,
  } = useMutation({
    mutationFn: (file: File) => uploadAppGuide(appName, file),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.appGuides.detail(appName) });
      retryOpen();
    },
    onSettled: () => {
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
  });

  const {
    mutate: remove,
    isPending: removing,
    error: removeError,
  } = useMutation({
    mutationFn: () => removeAppGuide(appName),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.appGuides.detail(appName) });
      setViewState("missing");
    },
  });

  const manageError = uploadError ?? removeError;
  const hasGuide = viewState === "opened";

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">{appLabel}</span>
          <span>/</span>
          <span>User Guide</span>
        </div>
      </div>

      <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center px-6">
        {viewState === "loading" && (
          <>
            <Loader2 className="size-8 text-primary animate-spin" />
            <p className="text-sm text-muted-foreground">Opening the user guide…</p>
          </>
        )}

        {viewState === "opened" && (
          <>
            <BookOpen className="size-10 text-primary/40" />
            <p className="text-sm font-semibold text-foreground">Guide opened in a new tab</p>
            <p className="text-xs text-muted-foreground">You can close this tab, or open it again below.</p>
            <Button size="sm" variant="outline" onClick={retryOpen} className="mt-1 gap-1.5">
              <ExternalLink className="size-3.5" />
              Open again
            </Button>
          </>
        )}

        {viewState === "missing" && (
          <>
            <BookOpen className="size-10 text-muted-foreground/30" />
            <p className="text-sm font-semibold text-foreground">No user guide has been uploaded yet</p>
            {!canManage && (
              <p className="text-xs text-muted-foreground">
                Ask an administrator to upload one here.
              </p>
            )}
          </>
        )}

        {viewState === "error" && (
          <>
            <AlertCircle className="size-8 text-destructive/60" />
            <p className="text-sm text-muted-foreground">Failed to open the user guide.</p>
            <Button size="sm" variant="outline" onClick={retryOpen}>
              Try again
            </Button>
          </>
        )}

        {canManage && (
          <div className="mt-6 flex flex-col items-center gap-2 border-t border-border pt-6 w-full max-w-xs">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              Manage
            </p>
            {meta?.file_name && (
              <p className="text-xs text-muted-foreground truncate max-w-full">
                Current: {meta.file_name}
              </p>
            )}
            {manageError && (
              <p className="text-xs text-destructive">
                {manageError instanceof Error ? manageError.message : "Something went wrong."}
              </p>
            )}
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
                className="gap-1.5"
              >
                {uploading ? <Loader2 className="size-3.5 animate-spin" /> : <Upload className="size-3.5" />}
                {hasGuide || meta?.file_name ? "Replace Guide" : "Upload Guide"}
              </Button>
              {(hasGuide || meta?.file_name) && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-muted-foreground gap-1.5"
                  disabled={removing}
                  onClick={() => remove()}
                >
                  {removing ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" />}
                  Remove
                </Button>
              )}
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept="application/pdf"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload(file);
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}
