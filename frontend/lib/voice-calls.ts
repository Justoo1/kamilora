import { apiClient } from "@/lib/api-client";

/**
 * Voice and video calls (owner, 2026-12-02): call people who are online in the chat - one person,
 * or a group of up to ten - with sound, camera and screen sharing; anyone on a call can add more
 * people. Sound and picture go straight between the browsers (WebRTC, one connection for each pair
 * of people); Kamilora only passes the set-up messages, over the chat's live connection. Nothing is
 * recorded.
 */

const VC = "/voice_calls";

/** Owner, 2026-12-02: "up to 10 people" - with no media server, each browser sends to every other. */
export const MAX_CALL_PEOPLE = 10;

export interface CallPerson {
  id: string;
  name: string;
  picture?: string | null;
}

export type CallStatus = "ringing" | "answered" | "ended" | "declined" | "missed" | "cancelled" | "failed";
export type ParticipantStatus = "ringing" | "joined" | "declined" | "missed" | "left" | "cancelled";

export interface CallParticipant extends CallPerson {
  status: ParticipantStatus;
}

export interface VoiceCall {
  id: string;
  status: CallStatus;
  caller: CallPerson;
  participants: CallParticipant[];
  started_at: string;
  answered_at: string | null;
  ended_at: string | null;
}

export interface CallCandidate extends CallPerson {
  online: boolean;
  busy: boolean;
}

export type EndReason = "hangup" | "decline" | "cancel" | "no_answer" | "failed";
export type SignalKind = "offer" | "answer" | "ice" | "state";

/** Ask the call layer (mounted once for every page) to call people. detail: { people, video } */
export const VOICE_START_EVENT = "voice:start";
/** From the chat's live connection (see use-synapse-events). */
export const VOICE_RING_EVENT = "voice:ring";
export const VOICE_ANSWERED_EVENT = "voice:answered";
export const VOICE_UPDATE_EVENT = "voice:update";
export const VOICE_SIGNAL_EVENT = "voice:signal";
export const VOICE_ENDED_EVENT = "voice:ended";

export function callPeople(people: CallPerson[], video = false) {
  window.dispatchEvent(new CustomEvent(VOICE_START_EVENT, { detail: { people, video } }));
}

export function callPerson(person: CallPerson, video = false) {
  callPeople([person], video);
}

export function getIceServers() {
  return apiClient.get<{ ice_servers: RTCIceServer[]; relay: boolean }>(`${VC}/ice`);
}

/** People of your company who could be called: online first; whether each is on a call already. */
export function callCandidates(q = "", ids?: string[]) {
  const p = new URLSearchParams();
  if (q.trim()) p.set("q", q.trim());
  (ids ?? []).forEach((i) => p.append("ids", i));
  const qs = p.toString();
  return apiClient.get<CallCandidate[]>(`${VC}/people${qs ? `?${qs}` : ""}`);
}

export function startCall(calleeIds: string[], tabId: string, video = false) {
  return apiClient.post<{ call: VoiceCall; video: boolean }>(`${VC}/calls`, {
    callee_ids: calleeIds,
    tab_id: tabId,
    video,
  });
}

export function inviteToCall(callId: string, userIds: string[], video = false) {
  return apiClient.post<{ call: VoiceCall }>(`${VC}/calls/${callId}/invite`, { user_ids: userIds, video });
}

/** Join a call you're rung for. ``peers``: who is on it already - the joiner connects to each. */
export function answerCall(callId: string, tabId: string) {
  return apiClient.post<{ call: VoiceCall; peers: string[] }>(`${VC}/calls/${callId}/answer`, { tab_id: tabId });
}

/** Leave, decline or stop ringing. ``tabId``: the tab leaving - ignored by Kamilora while another tab of
 *  this person holds the call. ``keepalive``: still sent while the page is closing. */
export function endCall(callId: string, reason: EndReason, tabId?: string, keepalive = false) {
  return apiClient.post<{ call: VoiceCall; elsewhere?: boolean }>(
    `${VC}/calls/${callId}/end`,
    { reason, tab_id: tabId ?? null },
    keepalive ? { keepalive: true } : undefined,
  );
}

/** The tab on the call checks in (every 10 s); a 409 means the call is over for this person. */
export function beatCall(callId: string, tabId: string) {
  return apiClient.post<void>(`${VC}/calls/${callId}/beat`, { tab_id: tabId });
}

/** offer / answer / ice go to one person (``to``). "state" ({ video, screen, muted }) goes to ``to``,
 *  or to everyone on the call when ``to`` is left out. */
export function sendSignal(callId: string, kind: SignalKind, data: object, to?: string) {
  return apiClient.post<void>(`${VC}/calls/${callId}/signal`, { kind, data, to: to ?? null });
}

export function recentCalls(limit = 20) {
  return apiClient.get<VoiceCall[]>(`${VC}/calls?limit=${limit}`);
}
