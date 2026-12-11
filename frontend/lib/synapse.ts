import { API_BASE, apiClient } from "@/lib/api-client";

// ── Types ─────────────────────────────────────────────────────────────────────

export type ChannelType = "channel" | "dm" | "group";

export interface UserMini {
  id: string;
  full_name: string | null;
  email: string | null;
  picture: string | null;
}

export interface ChannelMemberInfo extends UserMini {
  is_admin: boolean;
  /** On the linked record's team; follows the record, not removable by hand. */
  managed: boolean;
}

export interface PendingInvite {
  invite_id: string;
  user: UserMini;
  invited_by: UserMini | null;
  invited_at: string | null;
}

export interface LinkedRecordInfo {
  res_model: string;
  res_id: string;
  label: string;
  href: string | null;
}

export interface ChannelSummary {
  id: string;
  name: string | null;
  channel_type: ChannelType;
  is_private: boolean;
  description: string | null;
  member_count: number;
  unread_count: number;
  last_message: string | null;
  /** Who wrote `last_message`; null for a system post or an empty chat. */
  last_author: UserMini | null;
  last_activity_at: string | null;
  counterpart: UserMini | null;
  /** The viewer's own chat state (ADR 0001 D6). */
  is_muted: boolean;
  is_pinned: boolean;
  has_draft: boolean;
}

export interface LegalHoldInfo {
  placed_at: string;
  placed_by: UserMini | null;
  reason: string;
}

/** Who may start a new post in a channel (Teams' channel moderation). */
export type PostingPolicy = "everyone" | "admins";
export const POSTING_POLICY_LABELS: Record<PostingPolicy, string> = {
  everyone: "Everyone",
  admins: "Only admins",
};
/** How a channel shows its timeline. */
export type ChannelLayout = "chat" | "posts";
export const CHANNEL_LAYOUT_LABELS: Record<ChannelLayout, string> = {
  chat: "Chat",
  posts: "Posts",
};
/** ChannelMessage.subject's column length. */
export const MAX_SUBJECT_LENGTH = 200;
/** Latest replies a post card shows under it (the API's POST_PREVIEW_REPLIES). */
export const POST_PREVIEW_REPLIES = 2;

export interface ChannelDetail extends ChannelSummary {
  members: ChannelMemberInfo[];
  is_member: boolean;
  /** Set while the channel is on legal hold (exempt from auto-delete). */
  legal_hold: LegalHoldInfo | null;
  /** The viewer's unsent text, restored into the composer. */
  draft_body: string | null;
  /** Set when the channel belongs to an ERP record, e.g. a study (D11). */
  linked: LinkedRecordInfo | null;
  /** Your read cursor when this was fetched (before opening marked it read). */
  last_read_at: string | null;
  /** Invited but not joined yet (members only) — so nobody invites twice. */
  pending_invites: PendingInvite[];
  posting_policy: PostingPolicy;
  layout: ChannelLayout;
  /** Whether you may start a new post (moderated channels: admins only). */
  can_post: boolean;
}

/** A channel admin's settings; omitted fields stay as they are. */
export function updateChannelSettings(
  channelId: string,
  data: { posting_policy?: PostingPolicy; layout?: ChannelLayout },
): Promise<ChannelDetail> {
  return apiClient.patch<ChannelDetail>(`/synapse/channels/${channelId}/settings`, data);
}

/** Make a member a channel admin (moderator), or take it away. */
export function setMemberAdmin(
  channelId: string,
  userId: string,
  isAdmin: boolean,
): Promise<ChannelDetail> {
  return apiClient.put<ChannelDetail>(
    `/synapse/channels/${channelId}/members/${userId}/admin`,
    { is_admin: isAdmin },
  );
}

/** Withdraw a pending invite (the person who sent it, or a channel admin). */
export function cancelInvite(channelId: string, inviteId: string): Promise<ChannelDetail> {
  return apiClient.delete<ChannelDetail>(`/synapse/channels/${channelId}/invites/${inviteId}`);
}

/** A record's team chat, created on first use; opening it joins you (D11). */
export function openLinkedChannel(resModel: string, resId: string): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>("/synapse/linked-channels", {
    res_model: resModel,
    res_id: resId,
  });
}

export interface ChannelMessage {
  id: string;
  channel_id: string;
  author: UserMini | null;
  body: string | null;
  reply_to_id: string | null;
  reply_to: ReplyPreview | null;
  edited_at: string | null;
  deleted_at: string | null;
  created_at: string;
  attachments: Attachment[];
  reactions: ReactionSummary[];
  /** Set on a thread reply: the top-level message it belongs to. */
  thread_root_id: string | null;
  /** Set on a top-level message that has replies. */
  thread: ThreadInfo | null;
  pinned_at: string | null;
  pinned_by: UserMini | null;
  /** "system" posts come from a module (no author) — ADR 0001 D10. */
  kind: "user" | "system";
  source_app: string | null;
  /** ERP records the message links to; resolve per viewer for cards (D9). */
  record_refs: RecordRef[];
  /** People @mentioned (D15). */
  mentions: UserMini[];
  /** A channel post's subject line. */
  subject: string | null;
  /** Shown under a headline banner; always has a subject. */
  is_announcement: boolean;
}

export interface Attachment {
  id: string;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  /** Raster images preview inline; everything else downloads. */
  is_image: boolean;
  uploaded_by: UserMini | null;
  created_at: string | null;
  message_id: string | null;
  /** A Word or Excel file that opens in the live editor instead of downloading. */
  editable?: boolean;
}

/** What the browser needs to open one attachment in the live editor. */
export interface EditorSession {
  url: string;
  access_token: string;
  access_token_ttl: number;
  file_name: string;
  can_edit: boolean;
}

/** One saved copy of a live-edited attachment. 0 is the file as uploaded. */
export interface AttachmentVersion {
  version_no: number;
  saved_at: string | null;
  /** Who edited in that session; who uploaded (0); who restored. */
  editors: UserMini[];
  /** The version this one was restored from, when it wasn't made by editing. */
  restored_from: number | null;
  size_bytes: number;
  is_current: boolean;
}

export interface AttachmentHistory {
  file_name: string;
  can_restore: boolean;
  /** Newest first; the upload (0) is last. */
  versions: AttachmentVersion[];
}

export interface ChangePart {
  op: "same" | "removed" | "added";
  text: string;
}

/** One changed paragraph, cell or row. */
export interface ChangeBlock {
  /** Where it is, outside the body of a Word file: "Header", "Sheet1 · B4". */
  label: string | null;
  parts: ChangePart[];
}

export interface VersionChanges {
  version_no: number;
  compared_with: number;
  blocks: ChangeBlock[];
  /** Every change found; more than blocks.length when the list was cut short. */
  total: number;
}

export interface ReactionSummary {
  emoji: string;
  count: number;
  user_ids: string[];
  user_names: string[];
}

export interface ThreadInfo {
  reply_count: number;
  last_reply_at: string | null;
  /** Whether the viewer follows the thread (null in live broadcasts). */
  following: boolean | null;
  /** The latest replies, oldest first — filled in a Posts-layout channel only. */
  recent_replies?: ThreadReplyPreview[];
}

export interface ThreadReplyPreview {
  id: string;
  author: UserMini | null;
  /** Null once the reply is deleted. */
  snippet: string | null;
  is_deleted: boolean;
  created_at: string;
}

export interface ReplyPreview {
  id: string;
  author_name: string | null;
  snippet: string | null;
  is_deleted: boolean;
}

export interface InboxItem {
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  counterpart: UserMini | null;
  unread_count: number;
  last_message: string | null;
  last_author: UserMini | null;
  last_activity_at: string | null;
}

export interface ChatterNotificationItem {
  notification_id: string;
  res_model: string;
  res_id: string;
  message_type: string;
  preview: string | null;
  author: UserMini | null;
  created_at: string | null;
}

export interface ChannelInviteItem {
  invite_id: string;
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  is_private: boolean;
  member_count: number;
  invited_by: UserMini | null;
  created_at: string | null;
}

export interface ThreadInboxItem {
  root_id: string;
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  root_author: UserMini | null;
  root_preview: string | null;
  unread_count: number;
  last_reply_at: string | null;
}

/** A thread the viewer follows, read or not (GET /synapse/threads). */
export interface ThreadSummary {
  root_id: string;
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  root_author: UserMini | null;
  root_preview: string | null;
  reply_count: number;
  last_reply: string | null;
  last_reply_author: UserMini | null;
  last_reply_at: string | null;
  unread_count: number;
}

export interface InboxResponse {
  total_unread: number;
  items: InboxItem[];
  notifications: ChatterNotificationItem[];
  invites: ChannelInviteItem[];
  /** Followed threads with unread replies. */
  threads: ThreadInboxItem[];
  /** Chats the user muted (the live badge ignores them). */
  muted_channel_ids: string[];
  /** Unread messages that @mention the user, muted chats included. */
  mentions: MentionInboxItem[];
}

export interface MentionInboxItem {
  message_id: string;
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  thread_root_id: string | null;
  author: UserMini | null;
  preview: string | null;
  created_at: string;
}

export interface RetentionSettings {
  message_retention_days: number | null;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

/** Display title for a channel — its name, or the DM counterpart's name. */
/** Where a conversation opens. Direct messages live under /synapse/dms so the
 *  sidebar highlights "Direct Messages"; channels and group chats under
 *  /synapse/channels. ``query`` is appended as-is (e.g. "?thread=…"). */
export function conversationHref(
  channelId: string,
  channelType?: ChannelType | null,
  query = "",
): string {
  const base = channelType === "dm" ? "/synapse/dms" : "/synapse/channels";
  return `${base}/${channelId}${query}`;
}

export function channelTitle(
  channel: Pick<ChannelSummary, "name" | "channel_type" | "counterpart">,
): string {
  if (channel.name) return channel.name;
  if (channel.counterpart) {
    return channel.counterpart.full_name || channel.counterpart.email || "Direct message";
  }
  return channel.channel_type === "dm" ? "Direct message" : "Untitled channel";
}

// ── API ───────────────────────────────────────────────────────────────────────

export function listChannels(discover = false): Promise<ChannelSummary[]> {
  return apiClient.get<ChannelSummary[]>(
    `/synapse/channels${discover ? "?discover=true" : ""}`,
  );
}

/** Channel.name's column length, mirrored as the input's `maxLength` (CB-10). */
export const CHANNEL_NAME_MAX = 255;

export function createChannel(data: {
  name: string;
  description?: string | null;
  is_private?: boolean;
  member_ids?: string[];
}): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>("/synapse/channels", data);
}

export function getChannel(channelId: string): Promise<ChannelDetail> {
  return apiClient.get<ChannelDetail>(`/synapse/channels/${channelId}`);
}

export function joinChannel(channelId: string): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>(`/synapse/channels/${channelId}/join`, {});
}

export function openDm(userId: string): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>(`/synapse/dm/${userId}`, {});
}

/** Messages per page in a conversation (matches the API default). */
export const MESSAGE_PAGE_SIZE = 30;

/** A position in a timeline: (created_at, id) — the id breaks same-instant ties. */
export interface MessageCursor {
  created_at: string;
  id: string;
}

/**
 * One page of a conversation, oldest first. No cursor → the newest page.
 * ``before`` → the page just older than that message (scrolling up);
 * ``after`` → messages newer than it (catching up after a reconnect).
 * A full page means there may be more.
 */
export function listMessages(
  channelId: string,
  params: {
    limit?: number;
    before?: string | MessageCursor;
    after?: MessageCursor;
  } = {},
): Promise<ChannelMessage[]> {
  const qs = new URLSearchParams();
  if (params.limit != null) qs.set("limit", String(params.limit));
  if (typeof params.before === "string") {
    qs.set("before", params.before);
  } else if (params.before) {
    qs.set("before", params.before.created_at);
    qs.set("before_id", params.before.id);
  }
  if (params.after) {
    qs.set("after", params.after.created_at);
    qs.set("after_id", params.after.id);
  }
  const query = qs.toString();
  return apiClient.get<ChannelMessage[]>(
    `/synapse/channels/${channelId}/messages${query ? `?${query}` : ""}`,
  );
}

export function postMessage(
  channelId: string,
  body: string,
  replyToId?: string | null,
  extra: {
    attachmentIds?: string[];
    threadRootId?: string | null;
    mentionIds?: string[];
    subject?: string | null;
    isAnnouncement?: boolean;
  } = {},
): Promise<ChannelMessage> {
  return apiClient.post<ChannelMessage>(`/synapse/channels/${channelId}/messages`, {
    body,
    reply_to_id: replyToId ?? null,
    attachment_ids: extra.attachmentIds ?? [],
    thread_root_id: extra.threadRootId ?? null,
    mention_ids: extra.mentionIds ?? [],
    subject: extra.subject ?? null,
    is_announcement: extra.isAnnouncement ?? false,
  });
}

/** Pass ``subject`` (null clears it) only to change a post's subject. */
export function editMessage(
  channelId: string,
  messageId: string,
  body: string,
  subject?: string | null,
): Promise<ChannelMessage> {
  return apiClient.patch<ChannelMessage>(
    `/synapse/channels/${channelId}/messages/${messageId}`,
    subject === undefined ? { body } : { body, subject },
  );
}

export function deleteMessage(
  channelId: string,
  messageId: string,
): Promise<void> {
  return apiClient.delete<void>(
    `/synapse/channels/${channelId}/messages/${messageId}`,
  );
}

export function markRead(channelId: string, readAt?: string): Promise<void> {
  return apiClient.post<void>(`/synapse/channels/${channelId}/read`, {
    read_at: readAt ?? null,
  });
}

export function inviteUsers(
  channelId: string,
  userIds: string[],
): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>(`/synapse/channels/${channelId}/invite`, {
    user_ids: userIds,
  });
}

export function acceptInvite(inviteId: string): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>(`/synapse/invites/${inviteId}/accept`, {});
}

export function declineInvite(inviteId: string): Promise<void> {
  return apiClient.post<void>(`/synapse/invites/${inviteId}/decline`, {});
}

export function addMembers(
  channelId: string,
  userIds: string[],
): Promise<ChannelDetail> {
  return apiClient.post<ChannelDetail>(`/synapse/channels/${channelId}/members`, {
    user_ids: userIds,
  });
}

export function removeMember(channelId: string, userId: string): Promise<void> {
  return apiClient.delete<void>(`/synapse/channels/${channelId}/members/${userId}`);
}

export function deleteChannel(channelId: string): Promise<void> {
  return apiClient.delete<void>(`/synapse/channels/${channelId}`);
}

export function getInbox(): Promise<InboxResponse> {
  return apiClient.get<InboxResponse>("/synapse/inbox");
}

export function markNotificationRead(notificationId: string): Promise<void> {
  return apiClient.post<void>(`/synapse/inbox/${notificationId}/read`, {});
}

/** Frontend route for a Chatter notification's source record, by res_model.
 *  Returns null for models that require an async lookup (e.g. sop_versions). */
export function chatterRecordHref(resModel: string, resId: string): string | null {
  switch (resModel) {
    case "employees":
      return `/hr/employees/${resId}`;
    case "sop_documents":
      return `/sop-tracker/documents/${resId}`;
    case "support_tickets":
      return `/support/tickets/${resId}`;
    case "sale_orders":
      return `/sales/${resId}`;
    case "crm_opportunities":
      return `/crm/opportunities/${resId}`;
    case "partners":
      return `/partners/${resId}`;
    case "veterinary_case":
      return `/veterinary/cases/${resId}`;
    case "veterinary_observation":
      return `/veterinary/observations?focus=${resId}`;
    default:
      return null;
  }
}

/** Opening words of Procedures' "New SOP to read: <name>" notice
 *  (backend sop_tracker/services/readings.py — pinned by its test). */
export const SOP_READING_NOTICE_PREFIX = "New SOP to read";

/** Where clicking a notification goes. A "New SOP to read" notice opens My
 *  Readings for that SOP (the page fills the search with its version code);
 *  everything else opens its record, as chatterRecordHref decides. */
export function notificationHref(n: {
  res_model: string;
  res_id: string;
  preview: string | null;
}): string | null {
  if (n.res_model === "sop_documents" && n.preview?.startsWith(SOP_READING_NOTICE_PREFIX)) {
    return `/sop-tracker/readings?document_id=${encodeURIComponent(n.res_id)}`;
  }
  return chatterRecordHref(n.res_model, n.res_id);
}

/** Human-readable label for a res_model string shown in notification UI. */
export function resModelLabel(resModel: string): string {
  switch (resModel) {
    case "employees":       return "HR";
    case "sop_versions":    return "Procedures";
    case "sop_documents":   return "Procedures";
    case "support_tickets": return "Support";
    case "sale_orders":    return "Sales";
    case "crm_opportunities": return "CRM";
    case "partners":         return "Contacts";
    case "veterinary_case":
    case "veterinary_observation": return "Veterinary Care";
    default:                return resModel;
  }
}

export function listDirectory(search?: string): Promise<UserMini[]> {
  const query = search ? `?search=${encodeURIComponent(search)}` : "";
  return apiClient.get<UserMini[]>(`/synapse/directory${query}`);
}

export function searchMessages(
  channelId: string,
  q: string,
  limit = 50,
): Promise<ChannelMessage[]> {
  const qs = new URLSearchParams({ q, limit: String(limit) });
  return apiClient.get<ChannelMessage[]>(
    `/synapse/channels/${channelId}/messages/search?${qs.toString()}`,
  );
}

export function getRetentionSettings(): Promise<RetentionSettings> {
  return apiClient.get<RetentionSettings>("/synapse/settings/retention");
}

export function updateRetentionSettings(
  days: number | null,
): Promise<RetentionSettings> {
  return apiClient.patch<RetentionSettings>("/synapse/settings/retention", {
    message_retention_days: days,
  });
}

export interface ReminderSettings {
  reply_reminder_minutes: number | null;
}

export function getReminderSettings(): Promise<ReminderSettings> {
  return apiClient.get<ReminderSettings>("/synapse/settings/reminders");
}

export function updateReminderSettings(
  minutes: number | null,
): Promise<ReminderSettings> {
  return apiClient.patch<ReminderSettings>("/synapse/settings/reminders", {
    reply_reminder_minutes: minutes,
  });
}

export interface PresenceResponse {
  online_user_ids: string[];
}

export function getPresence(userIds?: string[]): Promise<PresenceResponse> {
  const query = userIds?.length
    ? `?${userIds.map((id) => `user_ids=${id}`).join("&")}`
    : "";
  return apiClient.get<PresenceResponse>(`/synapse/presence${query}`);
}

/**
 * URL for the realtime SSE stream. The access token is passed as a query param
 * because EventSource cannot set an Authorization header and the refresh cookie
 * is scoped to /auth.
 */
export function synapseStreamUrl(accessToken: string): string {
  return `${API_BASE}/synapse/events/stream?token=${encodeURIComponent(accessToken)}`;
}

// ── Compliance: revisions + legal hold (ADR 0001 D1) ─────────────────────────

export type RevisionKind = "original" | "edit" | "delete";

export const REVISION_KIND_LABELS: Record<RevisionKind, string> = {
  original: "Original",
  edit: "Before edit",
  delete: "Deleted text",
};

export type HoldAction = "placed" | "released";

export const HOLD_ACTION_LABELS: Record<HoldAction, string> = {
  placed: "Hold placed",
  released: "Hold released",
};

/** Max length of a legal-hold reason (matches the column). */
export const LEGAL_HOLD_REASON_MAX = 1000;

export interface MessageRevision {
  id: string;
  kind: RevisionKind;
  body: string;
  subject: string | null;
  actor: UserMini | null;
  created_at: string;
}

export interface HoldEvent {
  id: string;
  action: HoldAction;
  reason: string;
  actor: UserMini | null;
  created_at: string;
}

export interface HeldChannel {
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelSummary["channel_type"];
  legal_hold: LegalHoldInfo;
}

export function fetchRevisions(channelId: string, messageId: string): Promise<MessageRevision[]> {
  return apiClient.get<MessageRevision[]>(
    `/synapse/channels/${channelId}/messages/${messageId}/revisions`,
  );
}

export function placeLegalHold(channelId: string, reason: string): Promise<LegalHoldInfo> {
  return apiClient.post<LegalHoldInfo>(`/synapse/channels/${channelId}/legal-hold`, { reason });
}

export function releaseLegalHold(channelId: string, reason: string): Promise<void> {
  return apiClient.post<void>(`/synapse/channels/${channelId}/legal-hold/release`, { reason });
}

export function fetchHoldEvents(channelId: string): Promise<HoldEvent[]> {
  return apiClient.get<HoldEvent[]>(`/synapse/channels/${channelId}/legal-hold/events`);
}

export function fetchLegalHolds(): Promise<HeldChannel[]> {
  return apiClient.get<HeldChannel[]>("/synapse/settings/legal-holds");
}

// ── Attachments, reactions, threads, typing (ADR 0001 D2–D5) ────────────────

/** Matches the API limit (backend/app/api/v1/synapse/constants.py). */
export const MAX_ATTACHMENT_BYTES = 4 * 1024 * 1024;
export const MAX_ATTACHMENTS_PER_MESSAGE = 10;
/** The file picker's filter. The server checks the real type from the bytes. */
export const ATTACHMENT_ACCEPT =
  ".pdf,.png,.jpg,.jpeg,.gif,.webp,.docx,.xlsx,.pptx,.csv,.txt";

export interface SynapsePage<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export function uploadAttachment(channelId: string, file: File): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<Attachment>(`/synapse/channels/${channelId}/attachments`, form);
}

/** The file's bytes, fetched with the user's credentials (downloads are
 *  membership-checked, so a plain <img src> can't load them). */
export function fetchAttachmentBlob(attachmentId: string): Promise<Blob> {
  return apiClient.getBlob(`/synapse/attachments/${attachmentId}`);
}

export function openEditorSession(attachmentId: string): Promise<EditorSession> {
  return apiClient.post<EditorSession>(`/synapse/attachments/${attachmentId}/editor-session`, {});
}

export function fetchAttachmentVersions(attachmentId: string): Promise<AttachmentHistory> {
  return apiClient.get<AttachmentHistory>(`/synapse/attachments/${attachmentId}/versions`);
}

export function fetchVersionChanges(
  attachmentId: string,
  versionNo: number,
): Promise<VersionChanges> {
  return apiClient.get<VersionChanges>(
    `/synapse/attachments/${attachmentId}/versions/${versionNo}/changes`,
  );
}

/** Makes an earlier copy the newest version; nothing is removed. */
export function restoreAttachmentVersion(
  attachmentId: string,
  versionNo: number,
): Promise<AttachmentHistory> {
  return apiClient.post<AttachmentHistory>(
    `/synapse/attachments/${attachmentId}/versions/${versionNo}/restore`,
    {},
  );
}

export async function downloadAttachment(attachment: Attachment): Promise<void> {
  const blob = await fetchAttachmentBlob(attachment.id);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = attachment.file_name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function fetchChannelFiles(
  channelId: string,
  params: { q?: string; sort?: string; page?: number; size?: number } = {},
): Promise<SynapsePage<Attachment>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<SynapsePage<Attachment>>(
    `/synapse/channels/${channelId}/files${query ? `?${query}` : ""}`,
  );
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function fetchReactionEmoji(): Promise<string[]> {
  return apiClient.get<string[]>("/synapse/reactions/emoji");
}

export function toggleReaction(
  channelId: string,
  messageId: string,
  emoji: string,
): Promise<ReactionSummary[]> {
  return apiClient.post<ReactionSummary[]>(
    `/synapse/channels/${channelId}/messages/${messageId}/reactions`,
    { emoji },
  );
}

export interface ThreadResponse {
  root: ChannelMessage;
  replies: ChannelMessage[];
  has_older: boolean;
  following: boolean;
}

export function fetchThread(
  channelId: string,
  rootId: string,
  before?: MessageCursor,
): Promise<ThreadResponse> {
  const qs = new URLSearchParams();
  if (before) {
    qs.set("before", before.created_at);
    qs.set("before_id", before.id);
  }
  const query = qs.toString();
  return apiClient.get<ThreadResponse>(
    `/synapse/channels/${channelId}/threads/${rootId}${query ? `?${query}` : ""}`,
  );
}

/** Threads you follow, newest reply first (the top-bar chat menu). */
export function listFollowedThreads(): Promise<ThreadSummary[]> {
  return apiClient.get<ThreadSummary[]>("/synapse/threads");
}

export function followThread(channelId: string, rootId: string): Promise<void> {
  return apiClient.post<void>(`/synapse/channels/${channelId}/threads/${rootId}/follow`, {});
}

export function unfollowThread(channelId: string, rootId: string): Promise<void> {
  return apiClient.delete<void>(`/synapse/channels/${channelId}/threads/${rootId}/follow`);
}

export function markThreadRead(channelId: string, rootId: string): Promise<void> {
  return apiClient.post<void>(`/synapse/channels/${channelId}/threads/${rootId}/read`, {});
}

export function signalTyping(channelId: string, threadRootId?: string | null): Promise<void> {
  const qs = threadRootId ? `?thread_root_id=${threadRootId}` : "";
  return apiClient.post<void>(`/synapse/channels/${channelId}/typing${qs}`, {});
}

// ── Chat state, settings, pins, search (ADR 0001 D6–D8) ─────────────────────

export const MAX_DRAFT_LENGTH = 20000;

export function setChannelMuted(channelId: string, muted: boolean): Promise<ChannelSummary> {
  return apiClient.put<ChannelSummary>(`/synapse/channels/${channelId}/mute`, { muted });
}

export function setChannelPinned(channelId: string, pinned: boolean): Promise<ChannelSummary> {
  return apiClient.put<ChannelSummary>(`/synapse/channels/${channelId}/pin`, { pinned });
}

/** Pinned chats first, then most recent activity — the server's order. */
export function sortChats<T extends ChannelSummary>(chats: T[]): T[] {
  return [...chats].sort((a, b) => {
    if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
    return (b.last_activity_at ?? "").localeCompare(a.last_activity_at ?? "");
  });
}

export function saveDraft(channelId: string, body: string | null): Promise<void> {
  return apiClient.put<void>(`/synapse/channels/${channelId}/draft`, { body });
}

export interface DraftItem {
  channel_id: string;
  channel_name: string | null;
  channel_type: ChannelType;
  counterpart: UserMini | null;
  preview: string | null;
  updated_at: string | null;
}

export function fetchDrafts(): Promise<DraftItem[]> {
  return apiClient.get<DraftItem[]>("/synapse/drafts");
}

export function markAllRead(): Promise<void> {
  return apiClient.post<void>("/synapse/read-all", {});
}

export interface SynapseUserSettings {
  enter_to_send: boolean;
}

export function fetchMySettings(): Promise<SynapseUserSettings> {
  return apiClient.get<SynapseUserSettings>("/synapse/settings/me");
}

export function updateMySettings(
  patch: Partial<SynapseUserSettings>,
): Promise<SynapseUserSettings> {
  return apiClient.patch<SynapseUserSettings>("/synapse/settings/me", patch);
}

export function fetchPins(channelId: string): Promise<ChannelMessage[]> {
  return apiClient.get<ChannelMessage[]>(`/synapse/channels/${channelId}/pins`);
}

export function pinMessage(channelId: string, messageId: string): Promise<ChannelMessage> {
  return apiClient.post<ChannelMessage>(
    `/synapse/channels/${channelId}/messages/${messageId}/pin`,
    {},
  );
}

export function unpinMessage(channelId: string, messageId: string): Promise<ChannelMessage> {
  return apiClient.delete<ChannelMessage>(
    `/synapse/channels/${channelId}/messages/${messageId}/pin`,
  );
}

export interface SearchHit {
  message: ChannelMessage;
  channel_id: string;
  channel_type: ChannelType;
  channel_title: string;
}

export interface SearchParams {
  q: string;
  channel_id?: string;
  author_id?: string;
  date_from?: string;
  date_to?: string;
  has_file?: boolean;
  page?: number;
  size?: number;
}

export function searchAll(params: SearchParams): Promise<SynapsePage<SearchHit>> {
  const qs = new URLSearchParams({ q: params.q });
  if (params.channel_id) qs.set("channel_id", params.channel_id);
  if (params.author_id) qs.set("author_id", params.author_id);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.has_file) qs.set("has_file", "true");
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  return apiClient.get<SynapsePage<SearchHit>>(`/synapse/search?${qs.toString()}`);
}

// ── Record cards, sharing, feeds (ADR 0001 D9, D10) ─────────────────────────

export interface RecordRef {
  res_model: string;
  res_id: string;
}

export interface RecordCard extends RecordRef {
  /** false → "Record not found". */
  found: boolean;
  /** false → "Restricted record": nothing else is sent. */
  accessible: boolean;
  label: string | null;
  title: string | null;
  subtitle: string | null;
  status: string | null;
  href: string | null;
}

export const refKey = (r: RecordRef) => `${r.res_model}:${r.res_id}`;

export function resolveRecords(refs: RecordRef[]): Promise<RecordCard[]> {
  return apiClient.post<RecordCard[]>("/synapse/records/resolve", { refs });
}

export function shareRecord(payload: {
  channel_id: string;
  res_model: string;
  res_id: string;
  comment: string;
}): Promise<ChannelMessage> {
  return apiClient.post<ChannelMessage>("/synapse/share", payload);
}

/** Whether everyone in a chat could open a record before it's shared there:
 *  `message` says who couldn't and what to do instead. */
export interface ShareCheck {
  allowed: boolean;
  blocked: UserMini[];
  message: string | null;
}

export function checkShare(params: {
  channel_id: string;
  res_model: string;
  res_id: string;
}): Promise<ShareCheck> {
  const qs = new URLSearchParams(params);
  return apiClient.get<ShareCheck>(`/synapse/share/check?${qs.toString()}`);
}

export interface FeedInfo {
  key: string;
  label: string;
  app_name: string;
}

export interface ChannelFeedItem extends FeedInfo {
  subscribed_at: string | null;
}

export function fetchFeeds(): Promise<FeedInfo[]> {
  return apiClient.get<FeedInfo[]>("/synapse/feeds");
}

export function fetchChannelFeeds(channelId: string): Promise<ChannelFeedItem[]> {
  return apiClient.get<ChannelFeedItem[]>(`/synapse/channels/${channelId}/feeds`);
}

export function subscribeFeed(channelId: string, key: string): Promise<ChannelFeedItem[]> {
  return apiClient.post<ChannelFeedItem[]>(`/synapse/channels/${channelId}/feeds`, { key });
}

export function unsubscribeFeed(channelId: string, key: string): Promise<ChannelFeedItem[]> {
  return apiClient.delete<ChannelFeedItem[]>(
    `/synapse/channels/${channelId}/feeds/${encodeURIComponent(key)}`,
  );
}

/** "environmental" → "Environmental" for a system post's byline. */
export function appLabel(app: string | null): string {
  if (!app) return "System";
  return app.replace(/[_.-]+/g, " ").replace(/^./, (c) => c.toUpperCase());
}

// ── Admin settings + AI catch-up (ADR 0001 D12, D14) ────────────────────────

/** Bounds shared with AdminSettingsUpdate (backend synapse/schemas.py). */
export const RETENTION_DAYS = { min: 1, max: 3650 } as const;
export const REMINDER_MINUTES = { min: 1, max: 10080 } as const;

export interface SynapseAdminSettings {
  /** null = auto-delete off (messages kept forever). */
  message_retention_days: number | null;
  /** null = reminder emails off. */
  reply_reminder_minutes: number | null;
  ai_catchup_enabled: boolean;
  /** The deployment's own AI switch; when false the company switch does nothing. */
  ai_available: boolean;
  ai_provider: string | null;
}

export function fetchAdminSettings(): Promise<SynapseAdminSettings> {
  return apiClient.get<SynapseAdminSettings>("/synapse/settings/admin");
}

export function updateAdminSettings(
  patch: Partial<Pick<SynapseAdminSettings, "message_retention_days" | "reply_reminder_minutes" | "ai_catchup_enabled">>,
): Promise<SynapseAdminSettings> {
  return apiClient.patch<SynapseAdminSettings>("/synapse/settings/admin", patch);
}

export interface SynapseFeatures {
  ai_catchup: boolean;
}

export function fetchSynapseFeatures(): Promise<SynapseFeatures> {
  return apiClient.get<SynapseFeatures>("/synapse/features");
}

/** ``since`` = your read cursor when you opened the chat (null = never read). */
export function startCatchup(
  channelId: string,
  since: string | null,
): Promise<{ request_id: string; message_count: number; mode: "unread" | "recent" }> {
  return apiClient.post(`/synapse/channels/${channelId}/catch-up`, { since });
}
