import { Suspense } from "react";
import { ChannelListContent } from "../components/ChannelListContent";

export default function SynapseChannelsPage() {
  return (
    <Suspense>
      <ChannelListContent />
    </Suspense>
  );
}
