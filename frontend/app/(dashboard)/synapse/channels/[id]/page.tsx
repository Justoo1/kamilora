"use client";

import { use } from "react";
import { ConversationView } from "../../components/ConversationView";

export default function ChannelConversationPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return (
    <div className="h-full min-h-0">
      {/* Keyed so switching conversations starts from a clean state. */}
      <ConversationView key={id} channelId={id} />
    </div>
  );
}
