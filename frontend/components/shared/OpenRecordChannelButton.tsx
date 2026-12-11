"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { Loader2, MessagesSquare } from "lucide-react";

import { openLinkedChannel } from "@/lib/synapse";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { Button } from "@/components/ui/button";

/**
 * Open (creating on first use) the Synapse chat that belongs to a record, e.g.
 * a study's team channel (ADR 0001 D11). Opening it joins you; the record's
 * team is kept in step by Synapse.
 */
export function OpenRecordChannelButton({
  resModel,
  resId,
  label = "Open team chat",
  className,
}: {
  resModel: string;
  resId: string;
  label?: string;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <Button
      size="sm"
      variant="outline"
      className={className}
      disabled={busy}
      title="Chat with this record's team in Synapse"
      onClick={async () => {
        setBusy(true);
        try {
          const channel = await openLinkedChannel(resModel, resId);
          router.push(`/synapse/channels/${channel.id}`);
        } catch (err) {
          toast(formErrorFrom(err, "Couldn't open the chat.") ?? "Couldn't open the chat.", "error");
          setBusy(false);
        }
      }}
    >
      {busy ? <Loader2 className="size-3.5 animate-spin" /> : <MessagesSquare className="size-3.5" />}
      {label}
    </Button>
  );
}
