"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { useAuth } from "@/context/auth-context";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { Button } from "@/components/ui/button";
import {
  Bell,
  BellOff,
  ChevronDown,
  ChevronRight,
  Loader2,
  MessagesSquare,
  Share2,
} from "lucide-react";
import { ShareToSynapseDialog } from "@/components/shared/ShareToSynapseDialog";
import {
  getThread,
  getThreadCount,
  getFollowers,
  postMessage,
  deleteMessage,
  addFollower,
  removeFollower,
  chatterErrorMessage,
  type ChatterMessage,
  type Follower,
} from "@/lib/chatter";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { ActivitiesPanel, ScheduleActivityButton, useRecordActivities } from "./ActivitiesPanel";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";

/** Messages per page: the latest ten, then "Show older" pages back. A thread
 *  used to load a hundred at once and grew without end on a busy record
 *  (CRM QA round 1, Q9). */
const PAGE = 10;

/** The records whose Audit Trail was opened since the page loaded. Some pages
 *  remount the panel to reload it after an action (a supply request keys it on
 *  its state), which folded a thread the reader had opened right after they
 *  pressed Approve. Opened stays opened until a reload (2026-10-21). */
const opened = new Set<string>();

/**
 * Drop-in record discussion thread. Embed on any detail page of a Chatter-enabled
 * record:  `<Chatter resModel="employees" resId={id} />`.
 *
 * Shows the followers bar, a composer (comment / internal note), and the message
 * timeline — including auto-generated field-change ("tracking") entries. The
 * header folds the composer and timeline away, and every page starts folded:
 * the thread opens when someone presses the header, and a reload closes it
 * again (Nii, 2026-10-21: "should always be closed unless user has
 * specifically clicked to show"). Before, only a record that reads like a form
 * (a quotation, an opportunity, a contact) started folded.
 */
export function Chatter({
  resModel,
  resId,
  title = "Audit Trail",
  activities = false,
  startFolded = true,
}: {
  resModel: string;
  resId: string;
  title?: string;
  /** Offer scheduled activities on this record. Opt-in per page (decision
   *  N6): quotations, contacts and opportunities pass it; every other page
   *  keeps the thread it had. With nothing scheduled it is one "Schedule
   *  activity" button in the header; once there is a next step, the
   *  Activities card sits above the thread. */
  activities?: boolean;
  /** Start with the composer and timeline folded behind the header — the
   *  default everywhere (2026-10-21; decision 38 did it for three pages). A
   *  scheduled next step is not history, so its card stays in view either
   *  way. */
  startFolded?: boolean;
}) {
  const { state } = useAuth();
  const me = state.status === "authenticated" ? state.user : null;
  const panelId = useId();

  const record = `${resModel}:${resId}`;
  const [open, setOpen] = useState(!startFolded || opened.has(record));
  const toggle = () => {
    if (open) opened.delete(record);
    else opened.add(record);
    setOpen(!open);
  };
  const [scheduling, setScheduling] = useState(false);
  const [sharing, setSharing] = useState(false);
  const nextSteps = useRecordActivities(resModel, resId, activities);
  const openActivities = nextSteps.data ?? [];
  // The card earns its place only with something on it (or a form being
  // filled, or a failure to say). Empty, the whole panel is the header button;
  // nothing shows until the first answer so the card does not blink in.
  const showCard = activities && (openActivities.length > 0 || scheduling || !!nextSteps.error);
  const showScheduleButton = activities && !showCard && !nextSteps.isLoading;
  const [messages, setMessages] = useState<ChatterMessage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [followers, setFollowers] = useState<Follower[]>([]);
  const [loading, setLoading] = useState(true);
  const [olderBusy, setOlderBusy] = useState(false);
  // Two, deliberately. `loadError` replaces the timeline, because there is no
  // thread to show. `actionError` is a banner: a failed post, delete or follow
  // must not blank out the messages the reader can still see.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const [thread, follows, count] = await Promise.all([
        getThread(resModel, resId, { limit: PAGE }),
        getFollowers(resModel, resId),
        // A figure on the header, not the thread: losing it must not blank
        // the timeline.
        getThreadCount(resModel, resId)
          .then((c) => c.total)
          .catch(() => null),
      ]);
      setMessages(thread);
      setFollowers(follows);
      setTotal(count);
    } catch (err) {
      setLoadError(chatterErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [resModel, resId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  // Live updates: the global Synapse SSE stream (mounted in the dashboard layout)
  // re-broadcasts chatter notifications as a DOM event. Reload the thread when one
  // targets *this* record. (Notifications reach followers/mentioned users; the
  // author already sees their own posts immediately.)
  useEffect(() => {
    const onChatter = (ev: Event) => {
      const data = (ev as CustomEvent).detail;
      if (data?.res_model === resModel && data?.res_id === resId) {
        void load();
      }
    };
    window.addEventListener(SYNAPSE_CHATTER_EVENT, onChatter);
    return () => window.removeEventListener(SYNAPSE_CHATTER_EVENT, onChatter);
  }, [resModel, resId, load]);

  const isFollowing = !!me && followers.some((f) => f.user_id === me.id);
  // Messages arrive oldest first; the one at index 0 is where "older" begins.
  const older = total === null ? 0 : Math.max(total - messages.length, 0);

  const loadOlder = async () => {
    const oldest = messages[0];
    if (!oldest || olderBusy) return;
    setOlderBusy(true);
    setActionError(null);
    try {
      const more = await getThread(resModel, resId, { limit: PAGE, before: oldest.created_at });
      setMessages((prev) => [...more, ...prev]);
      // Nothing older after all: the count was from before a delete elsewhere.
      if (more.length === 0) setTotal(messages.length);
    } catch (err) {
      setActionError(chatterErrorMessage(err, "load older messages"));
    } finally {
      setOlderBusy(false);
    }
  };

  const handleSend = async (
    body: string,
    isInternal: boolean,
    mentionedUserIds: string[],
  ) => {
    setActionError(null);
    try {
      await postMessage(resModel, resId, {
        body,
        is_internal: isInternal,
        // A Log note notifies only the people it @mentions; a Comment
        // notifies every follower (Odoo's behaviour).
        message_type: isInternal ? "note" : "comment",
        mentioned_user_ids: mentionedUserIds,
      });
    } catch (err) {
      setActionError(chatterErrorMessage(err, "post that message"));
      // Re-thrown so the Composer keeps the draft instead of clearing a message
      // that never sent.
      throw err;
    }
    await load();
  };

  const handleDelete = async (id: string) => {
    setActionError(null);
    setMessages((prev) => prev.filter((m) => m.id !== id));
    setTotal((prev) => (prev === null ? prev : Math.max(prev - 1, 0)));
    try {
      await deleteMessage(id);
    } catch (err) {
      // The message reappearing was the only signal that this failed.
      setActionError(chatterErrorMessage(err, "delete that message"));
      await load(); // restore
    }
  };

  const toggleFollow = async () => {
    if (!me || busy) return;
    setBusy(true);
    setActionError(null);
    const wasFollowing = isFollowing;
    try {
      if (wasFollowing) {
        await removeFollower(resModel, resId, me.id);
      } else {
        await addFollower(resModel, resId, me.id);
      }
      await load();
    } catch (err) {
      // This had no catch at all, so a failure was an unhandled rejection and
      // the button simply did nothing.
      setActionError(
        chatterErrorMessage(
          err,
          wasFollowing ? "unfollow this record" : "follow this record",
        ),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {/* Header + followers bar */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <h3 className="text-sm font-semibold">
            <button
              type="button"
              aria-expanded={open}
              aria-controls={panelId}
              onClick={toggle}
              className="flex items-center gap-2 rounded-md text-foreground hover:text-primary"
            >
              {open ? (
                <ChevronDown className="size-4 text-muted-foreground" />
              ) : (
                <ChevronRight className="size-4 text-muted-foreground" />
              )}
              <MessagesSquare className="size-4 text-muted-foreground" />
              <span>{title}</span>
              {total !== null && total > 0 && (
                <span className="font-normal text-muted-foreground">
                  {" · "}
                  {total}
                </span>
              )}
            </button>
          </h3>
          {showScheduleButton && <ScheduleActivityButton onClick={() => setScheduling(true)} />}
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setSharing(true)}
            title="Post this record into a Synapse chat"
          >
            <Share2 className="size-3.5" /> Share
          </Button>
          {followers.length > 0 && (
            <div className="flex -space-x-2">
              {followers.slice(0, 5).map((f) => (
                <UserAvatar
                  key={f.user_id}
                  user={f}
                  size="sm"
                  className="ring-2 ring-background"
                />
              ))}
              {followers.length > 5 && (
                <span className="flex size-7 items-center justify-center rounded-full bg-muted text-[10px] font-medium ring-2 ring-background">
                  +{followers.length - 5}
                </span>
              )}
            </div>
          )}
          <Button
            type="button"
            size="sm"
            variant={isFollowing ? "secondary" : "outline"}
            onClick={() => void toggleFollow()}
            disabled={busy || !me}
          >
            {isFollowing ? (
              <>
                <BellOff className="size-3.5" /> Following
              </>
            ) : (
              <>
                <Bell className="size-3.5" /> Follow
              </>
            )}
          </Button>
        </div>
      </div>

      {actionError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          {actionError}
        </div>
      )}

      {showCard ? (
        <ActivitiesPanel
          resModel={resModel}
          resId={resId}
          activities={openActivities}
          error={nextSteps.error}
          scheduling={scheduling}
          onSchedulingChange={setScheduling}
          onChanged={() => void load()}
        />
      ) : null}

      {open && (
        <div id={panelId} className="flex flex-col gap-3">
          <Composer onSend={handleSend} disabled={loading} />

          {/* Timeline */}
          {loading ? (
            <div className="flex items-center justify-center py-8 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : loadError ? (
            <div className="py-6 text-center text-sm text-destructive">{loadError}</div>
          ) : messages.length === 0 ? (
            <div className="py-8 text-center text-sm text-muted-foreground">
              No activity yet. Post the first comment.
            </div>
          ) : (
            <div className="divide-y">
              {[...messages].reverse().map((m) => (
                <MessageItem
                  key={m.id}
                  message={m}
                  canDelete={
                    m.message_type !== "tracking" &&
                    !m.is_system &&
                    !!me &&
                    (me.is_admin || me.id === m.author?.id)
                  }
                  onDelete={handleDelete}
                />
              ))}
            </div>
          )}

          {!loading && !loadError && older > 0 && (
            <button
              type="button"
              disabled={olderBusy}
              onClick={() => void loadOlder()}
              className="self-center rounded-lg border border-border px-3 py-1.5 text-xs text-muted-foreground hover:bg-muted/50 hover:text-foreground disabled:opacity-50"
            >
              {olderBusy ? "Loading…" : `Show older (${older} more)`}
            </button>
          )}
        </div>
      )}
      {sharing && (
        <ShareToSynapseDialog
          resModel={resModel}
          resId={resId}
          onClose={() => setSharing(false)}
        />
      )}
    </div>
  );
}
