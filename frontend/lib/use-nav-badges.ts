"use client";

import {
  selectChannelUnread,
  selectDmUnread,
  selectTotalUnread,
  useSynapseStore,
} from "@/store/synapse-store";

/**
 * Resolves live unread counts for sidebar nav links keyed by `NavLink.badgeKey`.
 * Currently backed by the Synapse store; returns 0 for any unknown key so the
 * shared `AppSidebar` can call this unconditionally for every app.
 */
export function useNavBadges(): Record<string, number> {
  const inbox = useSynapseStore(selectTotalUnread);
  const dms = useSynapseStore(selectDmUnread);
  const channels = useSynapseStore(selectChannelUnread);
  return {
    "synapse:inbox": inbox,
    "synapse:dms": dms,
    "synapse:channels": channels,
  };
}
