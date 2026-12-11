"use client";

import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, FileText, Loader2, X } from "lucide-react";

import { type Attachment, openEditorSession } from "@/lib/synapse";
import { formErrorFrom } from "@/lib/api-errors";
import { holdActivity } from "@/lib/idle-tracker";

const FRAME_NAME = "synapse-live-doc";

/** A Word or Excel attachment in the live editor, over the whole page.
 *
 *  The editor is another server shown in a frame. Kamilora gives this browser a
 *  pass for this one file; the form below hands it to the editor, which then
 *  fetches the file from Kamilora and saves it back there. Everyone who opens the
 *  same file edits it together. */
export function LiveDocEditor({
  attachment,
  onClose,
}: {
  attachment: Attachment;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const formRef = useRef<HTMLFormElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const sent = useRef(false);

  const { data: session, error } = useQuery({
    queryKey: ["synapse", "editor-session", attachment.id],
    queryFn: () => openEditorSession(attachment.id),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (!session) return;
    if (!sent.current) {
      sent.current = true;
      formRef.current?.submit();
    }
    const origin = new URL(session.url).origin;
    // Typing in the frame is invisible to Kamilora's idle timer, so hold the
    // session while the editor reports the person as active.
    let release: (() => void) | null = holdActivity();
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== origin || typeof event.data !== "string") return;
      let message: { MessageId?: string; Values?: { Status?: string } };
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message.MessageId === "App_LoadingStatus" && message.Values?.Status === "Frame_Ready") {
        frameRef.current?.contentWindow?.postMessage(
          JSON.stringify({ MessageId: "Host_PostmessageReady" }),
          origin,
        );
      } else if (message.MessageId === "User_Idle") {
        release?.();
        release = null;
      } else if (message.MessageId === "User_Active" && !release) {
        release = holdActivity();
      }
    };
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("message", onMessage);
      release?.();
    };
  }, [session]);

  const close = () => {
    // The file's size may have changed; refresh what the channel shows.
    qc.invalidateQueries({ queryKey: ["synapse", "files"] });
    onClose();
  };

  const message = error ? formErrorFrom(error, "Couldn't open this file.") : null;

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex flex-col bg-background"
      role="dialog"
      aria-modal="true"
      aria-label={attachment.file_name}
    >
      <div className="flex h-11 shrink-0 items-center gap-3 border-b border-border px-3">
        <FileText className="size-4 shrink-0 text-primary" />
        <span className="min-w-0 flex-1 truncate text-sm font-medium" title={attachment.file_name}>
          {attachment.file_name}
        </span>
        {session && !session.can_edit && (
          <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
            View only
          </span>
        )}
        <button
          type="button"
          onClick={close}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted"
        >
          <X className="size-3.5" /> Close
        </button>
      </div>

      {message ? (
        <div className="flex flex-1 items-center justify-center p-6">
          <p className="flex items-center gap-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {message}
          </p>
        </div>
      ) : (
        <div className="relative min-h-0 flex-1">
          {!session && (
            <div className="absolute inset-0 flex items-center justify-center text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          )}
          {session && (
            <form
              ref={formRef}
              action={session.url}
              method="post"
              target={FRAME_NAME}
              encType="multipart/form-data"
              className="hidden"
            >
              <input type="hidden" name="access_token" value={session.access_token} />
              <input type="hidden" name="access_token_ttl" value={session.access_token_ttl} />
            </form>
          )}
          <iframe
            ref={frameRef}
            name={FRAME_NAME}
            title={attachment.file_name}
            allow="clipboard-read *; clipboard-write *"
            allowFullScreen
            className="size-full border-0"
          />
        </div>
      )}
    </div>,
    document.body,
  );
}
