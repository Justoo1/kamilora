"use client";

import { useEffect, useRef, useState } from "react";
import {
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  MonitorOff,
  MonitorUp,
  Phone,
  PhoneIncoming,
  PhoneOff,
  UserPlus,
  Video,
  VideoOff,
  X,
} from "lucide-react";

import { useAuth } from "@/context/auth-context";
import { ApiError } from "@/lib/api-client";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  MAX_CALL_PEOPLE,
  VOICE_ANSWERED_EVENT,
  VOICE_ENDED_EVENT,
  VOICE_RING_EVENT,
  VOICE_SIGNAL_EVENT,
  VOICE_START_EVENT,
  VOICE_UPDATE_EVENT,
  answerCall,
  beatCall,
  endCall,
  getIceServers,
  sendSignal,
  startCall,
  type CallParticipant,
  type CallPerson,
  type CallStatus,
  type EndReason,
  type VoiceCall,
} from "@/lib/voice-calls";

import { AddPeople } from "@/app/(dashboard)/synapse/components/calls/AddPeople";
import { PRODUCT_NAME } from "@/lib/product";

/**
 * Voice and video calls (owner, 2026-12-02). Mounted once in the dashboard layout, so a call rings on
 * every Kamilora page and keeps going while the person moves around Kamilora. Nothing is recorded.
 *
 * Groups of up to ten, with no media server ("mesh"): each pair of people on the call has its own
 * browser-to-browser connection. Whoever joins connects to everyone already on the call (so two
 * people never start the same connection at once; if they ever do, the one with the lower id gives
 * way). Kamilora passes only the set-up messages.
 *
 * Video: every connection carries one video channel from the start. The camera, or a shared screen,
 * is put into it or taken out without new set-up; a short "state" message tells the others whether
 * to show a picture, whether it's a screen, and whether the person is muted. As more people join,
 * each picture is sent smaller and at a lower rate, because each browser sends its picture to every
 * other person on the call. One person shares a screen at a time.
 */

type Phase = "idle" | "outgoing" | "incoming" | "joining" | "in_call" | "ended";

interface Peer {
  id: string;
  pc: RTCPeerConnection;
  videoTx: RTCRtpTransceiver | null;
  audio: MediaStream | null;
  video: MediaStream | null;
  /** Network candidates that arrived before the other side's description. */
  ice: RTCIceCandidateInit[];
  link: "connecting" | "connected" | "lost";
  lostTimer: number | null;
}

interface PeerState {
  video: boolean;
  screen: boolean;
  muted: boolean;
}

const CALLER_GIVES_UP_MS = 40_000;
const RING_STOPS_MS = 45_000;
const LOST_AFTER_MS = 12_000;
/** Someone rung this long ago without answering is no longer shown (Kamilora counts them as missed). */
const RINGING_SHOWN_MS = 60_000;
/** The tab on a call checks in with Kamilora this often; one silent for 45 s is taken off the call. */
const BEAT_MS = 10_000;

const ENDED_NOTE: Partial<Record<CallStatus, string>> = {
  declined: "The call was declined.",
  missed: "No answer.",
  ended: "Call ended.",
  failed: "The call was lost.",
  cancelled: "Call cancelled.",
};

/** How much each browser sends to each other person, by the number of people on the call. */
function quality(people: number, screen: boolean) {
  if (screen) {
    if (people <= 2) return { maxBitrate: 2_500_000, maxFramerate: 15, scale: 1 };
    if (people <= 4) return { maxBitrate: 1_200_000, maxFramerate: 10, scale: 1 };
    return { maxBitrate: 600_000, maxFramerate: people <= 6 ? 8 : 5, scale: 1 };
  }
  if (people <= 2) return { maxBitrate: 1_500_000, maxFramerate: 30, scale: 1 };
  if (people <= 4) return { maxBitrate: 600_000, maxFramerate: 24, scale: 1.5 };
  if (people <= 6) return { maxBitrate: 350_000, maxFramerate: 20, scale: 2 };
  return { maxBitrate: 200_000, maxFramerate: 15, scale: 3 };
}

function errText(e: unknown, fallback: string) {
  return formErrorFrom(e, fallback) ?? fallback;
}

function initials(name: string) {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]?.toUpperCase())
      .join("") || "?"
  );
}

function clock(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function names(list: { name: string }[]) {
  const n = list.map((p) => p.name);
  if (n.length <= 2) return n.join(" and ");
  return `${n[0]}, ${n[1]} and ${n.length - 2} more`;
}

/** A soft repeating tone made in the browser (no sound files). Returns a function that stops it. */
function playTone(kind: "ring" | "back"): () => void {
  const Ctx =
    typeof window !== "undefined"
      ? window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      : undefined;
  if (!Ctx) return () => {};
  let ctx: AudioContext;
  try {
    ctx = new Ctx();
  } catch {
    return () => {};
  }
  void ctx.resume().catch(() => {});
  const beep = () => {
    const t = ctx.currentTime;
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0, t);
    gain.gain.linearRampToValueAtTime(kind === "ring" ? 0.12 : 0.06, t + 0.05);
    gain.gain.setValueAtTime(kind === "ring" ? 0.12 : 0.06, t + 0.9);
    gain.gain.linearRampToValueAtTime(0, t + 1);
    gain.connect(ctx.destination);
    for (const f of kind === "ring" ? [440, 480] : [425]) {
      const o = ctx.createOscillator();
      o.frequency.value = f;
      o.connect(gain);
      o.start(t);
      o.stop(t + 1);
    }
  };
  beep();
  const timer = window.setInterval(beep, kind === "ring" ? 2500 : 3000);
  return () => {
    window.clearInterval(timer);
    void ctx.close().catch(() => {});
  };
}

/** Put a stream into a video or audio element when it renders. */
const attach = (stream: MediaStream | null) => (el: HTMLMediaElement | null) => {
  if (el && stream && el.srcObject !== stream) {
    el.srcObject = stream;
    void el.play().catch(() => {});
  }
};

export function CallLayer() {
  const { state: auth } = useAuth();
  const authId = auth.status === "authenticated" ? auth.user.id : "";

  const [phase, setPhaseState] = useState<Phase>("idle");
  const [call, setCallState] = useState<VoiceCall | null>(null);
  const [from, setFrom] = useState<CallPerson | null>(null); // who rang me
  const [incomingVideo, setIncomingVideo] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [since, setSince] = useState<number | null>(null);
  const [missed, setMissed] = useState<CallPerson | null>(null);
  const [muted, setMuted] = useState(false);
  const [camera, setCamera] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [remote, setRemote] = useState<Record<string, PeerState>>({});
  const [big, setBig] = useState(false);
  const [adding, setAdding] = useState(false);
  const [, tick] = useState(0);
  const bump = () => tick((n) => n + 1);

  const myId = useRef("");
  const tabId = useRef("");
  const phaseRef = useRef<Phase>("idle");
  const callRef = useRef<VoiceCall | null>(null);
  const callId = useRef<string | null>(null);
  const fromRef = useRef<CallPerson | null>(null);
  const peers = useRef(new Map<string, Peer>());
  const earlyIce = useRef(new Map<string, RTCIceCandidateInit[]>());
  const remoteRef = useRef<Record<string, PeerState>>({});
  const ringSeen = useRef(new Map<string, number>());
  const iceServers = useRef<RTCIceServer[] | null>(null);
  const mic = useRef<MediaStream | null>(null);
  const cam = useRef<MediaStreamTrack | null>(null);
  const selfView = useRef<MediaStream | null>(null);
  const screen = useRef<MediaStreamTrack | null>(null);
  const mutedRef = useRef(false);
  const stopTone = useRef<() => void>(() => {});
  const timers = useRef<number[]>([]);
  /** Starting or answering a call is under way (mic/camera prompts, the request): no second one. */
  const starting = useRef(false);
  const camPending = useRef(false);
  /** Bumped by every cleanup: an await that comes back to a different value was overtaken. */
  const gen = useRef(0);
  const panel = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    myId.current = authId;
  }, [authId]);

  useEffect(() => {
    tabId.current =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }, []);

  // ── Small helpers (refs only, so the live-connection handlers below always see the latest) ──

  const setPhase = (p: Phase) => {
    phaseRef.current = p;
    setPhaseState(p);
  };
  const setCall = (c: VoiceCall | null) => {
    callRef.current = c;
    setCallState(c);
  };
  const setPeerState = (id: string, s: PeerState | null) => {
    const next = { ...remoteRef.current };
    if (s) next[id] = s;
    else delete next[id];
    remoteRef.current = next;
    setRemote(next);
  };
  const later = (fn: () => void, ms: number) => {
    timers.current.push(window.setTimeout(fn, ms));
  };
  const onCall = () => phaseRef.current === "outgoing" || phaseRef.current === "in_call" || phaseRef.current === "joining";
  const joined = (c: VoiceCall | null) => (c?.participants ?? []).filter((p) => p.status === "joined");
  const others = (c: VoiceCall | null) => joined(c).filter((p) => p.id !== myId.current);
  const outgoingVideo = () => screen.current ?? cam.current ?? null;
  const myState = (): PeerState => ({ video: !!outgoingVideo(), screen: !!screen.current, muted: mutedRef.current });

  const sendState = (to?: string) => {
    const id = callId.current;
    if (id) void sendSignal(id, "state", myState(), to).catch(() => {});
  };

  /** Each picture smaller and slower as the call grows: every browser sends to every other person. */
  const applyQuality = () => {
    const people = Math.max(2, joined(callRef.current).length);
    const q = quality(people, !!screen.current);
    for (const p of peers.current.values()) {
      const sender = p.videoTx?.sender;
      if (!sender) continue;
      const params = sender.getParameters();
      if (!params.encodings?.length) continue; // not set up yet: applied again once connected
      params.encodings[0].maxBitrate = q.maxBitrate;
      params.encodings[0].maxFramerate = q.maxFramerate;
      params.encodings[0].scaleResolutionDownBy = q.scale;
      void sender.setParameters(params).catch(() => {});
    }
  };

  const setVideoOut = async (track: MediaStreamTrack | null) => {
    await Promise.all(
      [...peers.current.values()].map((p) => p.videoTx?.sender.replaceTrack(track).catch(() => {}) ?? Promise.resolve()),
    );
    applyQuality();
  };

  const closePeer = (id: string) => {
    const p = peers.current.get(id);
    if (p) {
      if (p.lostTimer) window.clearTimeout(p.lostTimer);
      p.pc.onconnectionstatechange = null;
      p.pc.close();
      peers.current.delete(id);
    }
    earlyIce.current.delete(id);
    if (remoteRef.current[id]) setPeerState(id, null);
    bump();
  };

  /** Close everything this tab holds for the call. */
  const cleanup = () => {
    gen.current += 1;
    stopTone.current();
    stopTone.current = () => {};
    timers.current.forEach((t) => window.clearTimeout(t));
    timers.current = [];
    for (const id of [...peers.current.keys()]) closePeer(id);
    earlyIce.current.clear();
    ringSeen.current.clear();
    mic.current?.getTracks().forEach((t) => t.stop());
    mic.current = null;
    cam.current?.stop();
    cam.current = null;
    selfView.current = null;
    if (screen.current) {
      screen.current.onended = null;
      screen.current.stop();
    }
    screen.current = null;
    iceServers.current = null;
    mutedRef.current = false;
    remoteRef.current = {};
    callId.current = null;
    setRemote({});
    setMuted(false);
    setCamera(false);
    setSharing(false);
    setBig(false);
    setAdding(false);
    setSince(null);
    setIncomingVideo(false);
    if (typeof document !== "undefined" && document.fullscreenElement) void document.exitFullscreen().catch(() => {});
  };

  const finish = (endNote: string | null) => {
    cleanup();
    setNote(endNote);
    if (!endNote) {
      setCall(null);
      setPhase("idle");
      return;
    }
    setPhase("ended");
    later(() => {
      if (phaseRef.current === "ended") setPhase("idle");
    }, 4000);
  };

  /** Leave the call here and tell Kamilora (which tells the others). */
  const hangUp = (reason: EndReason, endNote: string | null) => {
    const id = callId.current;
    finish(endNote);
    if (id) void endCall(id, reason, tabId.current).catch(() => {});
  };

  const getMic = async () => {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("no-media");
    return navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
  };

  const micProblem = (e: unknown) =>
    e instanceof Error && e.message === "no-media"
      ? `This browser can't use a microphone here (${PRODUCT_NAME} must be opened over https or on localhost).`
      : `Allow the microphone for ${PRODUCT_NAME} in your browser to make or take calls.`;

  const ensureIce = async () => {
    if (iceServers.current) return iceServers.current;
    const r = await getIceServers().catch(() => ({ ice_servers: [] as RTCIceServer[], relay: false }));
    iceServers.current = r.ice_servers;
    return r.ice_servers;
  };

  /** Switch my camera on. False if the browser refused it. */
  const cameraOn = async (): Promise<boolean> => {
    if (cam.current) return true;
    if (camPending.current) return false; // the browser's camera prompt is already open
    camPending.current = true;
    const g = gen.current;
    let track: MediaStreamTrack | null = null;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("no-media");
      const s = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
        audio: false,
      });
      track = s.getVideoTracks()[0] ?? null;
    } catch {
      toast(`Allow the camera for ${PRODUCT_NAME} in your browser to show video. The call goes on with sound only.`);
      return false;
    } finally {
      camPending.current = false;
    }
    if (!track) return false;
    if (gen.current !== g) {
      track.stop(); // the call ended while the camera prompt was open
      return false;
    }
    cam.current = track;
    selfView.current = new MediaStream([cam.current]);
    setCamera(true);
    if (!screen.current) await setVideoOut(cam.current);
    if (onCall()) sendState();
    return true;
  };

  const cameraOff = () => {
    cam.current?.stop();
    cam.current = null;
    selfView.current = null;
    setCamera(false);
    if (!screen.current) void setVideoOut(null);
    sendState();
  };

  const stopSharing = () => {
    if (!screen.current) return;
    screen.current.onended = null;
    screen.current.stop();
    screen.current = null;
    setSharing(false);
    void setVideoOut(cam.current);
    sendState();
  };

  const startSharing = async () => {
    if (screen.current) return;
    const other = Object.entries(remoteRef.current).find(([, s]) => s.screen);
    if (other) {
      const who = callRef.current?.participants.find((p) => p.id === other[0])?.name ?? "Someone";
      toast(`${who} is sharing their screen. One person can share at a time.`);
      return;
    }
    if (!navigator.mediaDevices?.getDisplayMedia) {
      toast("This browser can't share a screen.");
      return;
    }
    let track: MediaStreamTrack | null = null;
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: { ideal: 15, max: 30 } }, audio: false });
      track = s.getVideoTracks()[0] ?? null;
    } catch {
      return; // the person chose Cancel in the browser's picker
    }
    if (!track) return;
    if (!onCall()) {
      track.stop(); // the call ended while the picker was open
      return;
    }
    track.contentHint = "detail"; // keep text sharp rather than motion smooth
    track.onended = () => stopSharing(); // the browser's own "Stop sharing" button
    screen.current = track;
    setSharing(true);
    await setVideoOut(track);
    sendState();
  };

  const flushIce = async (p: Peer) => {
    const list = p.ice;
    p.ice = [];
    for (const c of list) await p.pc.addIceCandidate(c).catch(() => {});
  };

  /** Everyone I had a connection with is unreachable: the call is lost for me. */
  const checkAllLost = () => {
    const list = [...peers.current.values()];
    if (list.length && list.every((p) => p.link === "lost") && others(callRef.current).length <= list.length) {
      hangUp("failed", "The call was lost. If you're on different networks, IT needs to set up the call relay.");
    }
  };

  /** A browser-to-browser connection with one person, with my microphone on it. Whoever starts it
   *  also opens the video channel (the other side takes it up when the offer arrives). */
  const makePeer = (id: string, starts: boolean): Peer => {
    const conn = new RTCPeerConnection({ iceServers: iceServers.current ?? [] });
    const p: Peer = { id, pc: conn, videoTx: null, audio: null, video: null, ice: earlyIce.current.get(id) ?? [], link: "connecting", lostTimer: null };
    earlyIce.current.delete(id);
    peers.current.set(id, p);
    const m = mic.current;
    m?.getTracks().forEach((t) => conn.addTrack(t, m));
    if (starts) p.videoTx = conn.addTransceiver("video", { direction: "sendrecv" });
    conn.onicecandidate = (e) => {
      const cid = callId.current;
      if (e.candidate && cid) void sendSignal(cid, "ice", e.candidate.toJSON(), id).catch(() => {});
    };
    conn.ontrack = (e) => {
      if (e.track.kind === "audio") p.audio = new MediaStream([e.track]);
      else if (e.track.kind === "video") p.video = new MediaStream([e.track]);
      bump();
    };
    conn.onconnectionstatechange = () => {
      if (peers.current.get(id)?.pc !== conn) return;
      const s = conn.connectionState;
      if (s === "connected") {
        if (p.lostTimer) window.clearTimeout(p.lostTimer);
        p.lostTimer = null;
        p.link = "connected";
        sendState(id);
        applyQuality();
      } else if (s === "failed") {
        p.link = "lost";
        checkAllLost();
      } else if (s === "disconnected") {
        if (!p.lostTimer) {
          p.lostTimer = window.setTimeout(() => {
            p.lostTimer = null;
            if (peers.current.get(id)?.pc === conn && conn.connectionState !== "connected") {
              p.link = "lost";
              bump();
              checkAllLost();
            }
          }, LOST_AFTER_MS);
        }
      }
      bump();
    };
    return p;
  };

  /** I've just joined: connect to someone already on the call. */
  const offerTo = async (id: string) => {
    const cid = callId.current;
    if (!cid || peers.current.has(id)) return;
    await ensureIce();
    const p = makePeer(id, true);
    const out = outgoingVideo();
    if (out && p.videoTx) await p.videoTx.sender.replaceTrack(out).catch(() => {});
    const offer = await p.pc.createOffer();
    await p.pc.setLocalDescription(offer);
    await sendSignal(cid, "offer", { type: offer.type, sdp: offer.sdp }, id);
  };

  /** Someone who just joined connects to me. */
  const onOffer = async (fromId: string, offer: RTCSessionDescriptionInit) => {
    const cid = callId.current;
    if (!cid) return;
    const existing = peers.current.get(fromId);
    if (existing) {
      // Both of us started a connection at once: the lower id gives way and takes the other's.
      if (existing.pc.signalingState === "have-local-offer" && myId.current > fromId) return;
      closePeer(fromId);
    }
    await ensureIce();
    const p = makePeer(fromId, false);
    await p.pc.setRemoteDescription(offer);
    const tx = p.pc.getTransceivers().find((t) => t.receiver.track?.kind === "video");
    if (tx) {
      tx.direction = "sendrecv";
      p.videoTx = tx;
      const out = outgoingVideo();
      if (out) await tx.sender.replaceTrack(out).catch(() => {});
    }
    await flushIce(p);
    const ans = await p.pc.createAnswer();
    await p.pc.setLocalDescription(ans);
    await sendSignal(cid, "answer", { type: ans.type, sdp: ans.sdp }, fromId);
  };

  const enterCall = () => {
    if (phaseRef.current === "in_call") return;
    stopTone.current();
    stopTone.current = () => {};
    setSince(Date.now());
    setPhase("in_call");
  };

  /** Who is on the call changed: drop connections to people who left; note who is being rung. */
  const onRoster = (c: VoiceCall) => {
    setCall(c);
    const now = Date.now();
    for (const p of c.participants) {
      if (p.status === "ringing") {
        if (!ringSeen.current.has(p.id)) ringSeen.current.set(p.id, now);
      } else ringSeen.current.delete(p.id);
    }
    const on = new Set(joined(c).map((p) => p.id));
    const live = phaseRef.current === "in_call" || phaseRef.current === "outgoing";
    if (live && myId.current && !on.has(myId.current)) {
      finish("Call ended.");
      return;
    }
    for (const id of [...peers.current.keys()]) if (!on.has(id)) closePeer(id);
    if (phaseRef.current === "outgoing" && others(c).length > 0) enterCall();
    applyQuality();
  };

  // ── Making a call ─────────────────────────────────────────────────────────

  const start = async (people: CallPerson[], video: boolean) => {
    if (starting.current || (phaseRef.current !== "idle" && phaseRef.current !== "ended")) {
      toast("You're already in a call.");
      return;
    }
    const list = people.filter((p) => p.id !== myId.current).slice(0, MAX_CALL_PEOPLE - 1);
    if (!list.length) return;
    starting.current = true;
    try {
      await dial(list, video);
    } finally {
      starting.current = false;
    }
  };

  const dial = async (list: CallPerson[], video: boolean) => {
    cleanup();
    setMissed(null);
    setFrom(null);
    const g = gen.current;
    let m: MediaStream;
    try {
      m = await getMic();
    } catch (e) {
      toast(micProblem(e));
      return;
    }
    if (gen.current !== g) {
      m.getTracks().forEach((t) => t.stop());
      return;
    }
    mic.current = m;
    if (video) await cameraOn();
    if (gen.current !== g) return;
    setCall({
      id: "",
      status: "ringing",
      caller: { id: myId.current, name: "You" },
      participants: list.map((p) => ({ ...p, status: "ringing" as const })),
      started_at: new Date().toISOString(),
      answered_at: null,
      ended_at: null,
    });
    setPhase("outgoing");
    void ensureIce();
    try {
      const r = await startCall(
        list.map((p) => p.id),
        tabId.current,
        video && !!cam.current,
      );
      if (gen.current !== g || phaseRef.current !== "outgoing") {
        // Cancelled while Kamilora was setting the call up: stop it ringing for the others.
        void endCall(r.call.id, "cancel", tabId.current).catch(() => {});
        return;
      }
      callId.current = r.call.id;
      onRoster(r.call);
    } catch (e) {
      if (gen.current !== g) return;
      finish(null);
      toast(errText(e, "The call couldn't be made."));
      return;
    }
    stopTone.current = playTone("back");
    later(() => {
      if (phaseRef.current === "outgoing") hangUp("no_answer", "No answer.");
    }, CALLER_GIVES_UP_MS);
  };

  // ── Taking a call ─────────────────────────────────────────────────────────

  const accept = async (withVideo: boolean) => {
    const cid = callId.current;
    if (!cid || starting.current || phaseRef.current !== "incoming") return; // e.g. a double-click
    starting.current = true;
    try {
      await join(cid, withVideo);
    } finally {
      starting.current = false;
    }
  };

  const join = async (cid: string, withVideo: boolean) => {
    stopTone.current();
    stopTone.current = () => {};
    const g = gen.current;
    let m: MediaStream;
    try {
      m = await getMic();
    } catch (e) {
      if (gen.current === g) hangUp("decline", micProblem(e));
      return;
    }
    if (gen.current !== g) {
      m.getTracks().forEach((t) => t.stop()); // the caller gave up, or another tab answered
      return;
    }
    mic.current = m;
    if (withVideo) await cameraOn();
    if (gen.current !== g) return;
    setPhase("joining");
    try {
      await ensureIce();
      const r = await answerCall(cid, tabId.current);
      onRoster(r.call);
      enterCall();
      for (const id of r.peers) void offerTo(id).catch(() => {});
    } catch (e) {
      hangUp("failed", errText(e, "The call couldn't be answered."));
    }
  };

  // ── Messages from the chat's live connection ──────────────────────────────

  const handlers = {
    start: (d: { people?: CallPerson[]; person?: CallPerson; video?: boolean }) => {
      const people = d.people ?? (d.person ? [d.person] : []);
      if (people.length) void start(people, !!d.video);
    },
    ring: (d: { call: VoiceCall; from: CallPerson; video?: boolean }) => {
      const c = d?.call;
      if (!c) return;
      if (starting.current || (phaseRef.current !== "idle" && phaseRef.current !== "ended")) return; // busy here
      cleanup();
      setMissed(null);
      callId.current = c.id;
      fromRef.current = d.from ?? c.caller;
      setFrom(fromRef.current);
      setCall(c);
      setIncomingVideo(!!d.video);
      setPhase("incoming");
      stopTone.current = playTone("ring");
      later(() => {
        if (phaseRef.current === "incoming" && callId.current === c.id) {
          setMissed(fromRef.current);
          hangUp("no_answer", null);
        }
      }, RING_STOPS_MS);
    },
    answered: (d: { call_id: string; tab_id: string }) => {
      if (d?.call_id !== callId.current) return;
      if (phaseRef.current === "incoming" && d.tab_id !== tabId.current) finish(null); // answered in another tab
    },
    update: (d: { call_id: string; call: VoiceCall }) => {
      if (!d?.call || d.call_id !== callId.current) return;
      if (phaseRef.current === "incoming" || phaseRef.current === "joining") setCall(d.call);
      else if (onCall()) onRoster(d.call);
    },
    signal: (d: { call_id: string; from: string; kind: string; data: Record<string, unknown> }) => {
      if (!d || d.call_id !== callId.current || !onCall()) return;
      const p = peers.current.get(d.from);
      if (d.kind === "state") {
        const s = { video: !!d.data?.video, screen: !!d.data?.screen, muted: !!d.data?.muted };
        setPeerState(d.from, s);
        if (s.screen) {
          setBig(true); // a shared screen is easier to read larger
          // Two people started sharing at once: the higher id stops.
          if (screen.current && myId.current > d.from) {
            stopSharing();
            toast("Someone else started sharing their screen at the same moment, so yours stopped.");
          }
        }
      } else if (d.kind === "ice") {
        const cand = d.data as RTCIceCandidateInit;
        if (p?.pc.remoteDescription) void p.pc.addIceCandidate(cand).catch(() => {});
        else if (p) p.ice.push(cand);
        else earlyIce.current.set(d.from, [...(earlyIce.current.get(d.from) ?? []), cand]);
      } else if (d.kind === "offer") {
        void onOffer(d.from, d.data as unknown as RTCSessionDescriptionInit).catch(() => {
          closePeer(d.from);
        });
      } else if (d.kind === "answer" && p && p.pc.signalingState === "have-local-offer") {
        void (async () => {
          await p.pc.setRemoteDescription(d.data as unknown as RTCSessionDescriptionInit);
          await flushIce(p);
        })().catch(() => closePeer(d.from));
      }
    },
    ended: (d: { call_id: string; status: CallStatus }) => {
      if (!d || d.call_id !== callId.current) return;
      if (phaseRef.current === "incoming") {
        if (d.status === "cancelled" || d.status === "missed") setMissed(fromRef.current);
        finish(null);
        return;
      }
      finish(ENDED_NOTE[d.status] ?? "Call ended.");
    },
  };
  const handlersRef = useRef(handlers);
  useEffect(() => {
    handlersRef.current = handlers;
  });

  useEffect(() => {
    const on = <K extends keyof typeof handlers>(name: string, key: K) => {
      const fn = (e: Event) => {
        const detail = (e as CustomEvent).detail;
        if (detail) (handlersRef.current[key] as (d: unknown) => void)(detail);
      };
      window.addEventListener(name, fn);
      return () => window.removeEventListener(name, fn);
    };
    const offs = [
      on(VOICE_START_EVENT, "start"),
      on(VOICE_RING_EVENT, "ring"),
      on(VOICE_ANSWERED_EVENT, "answered"),
      on(VOICE_UPDATE_EVENT, "update"),
      on(VOICE_SIGNAL_EVENT, "signal"),
      on(VOICE_ENDED_EVENT, "ended"),
    ];
    return () => offs.forEach((off) => off());
  }, []);

  // While on a call, check in with Kamilora (a tab that stops - closed, crashed, asleep - is taken off
  // the call there, and can't be dropped by this person's other tabs or computers until then);
  // leave the call if this tab is closed. A refused check-in means the call is over here.
  useEffect(() => {
    if (phase !== "in_call" && phase !== "outgoing") return;
    const beat = () => {
      const id = callId.current;
      if (!id) return;
      void beatCall(id, tabId.current).catch((e) => {
        if (callId.current === id && e instanceof ApiError && e.status === 409) finish("Call ended.");
      });
    };
    const t = window.setInterval(beat, BEAT_MS);
    const leave = () => {
      const id = callId.current;
      if (id) void endCall(id, "hangup", tabId.current, true).catch(() => {});
    };
    window.addEventListener("pagehide", leave);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("pagehide", leave);
    };
  }, [phase]); // eslint-disable-line react-hooks/exhaustive-deps -- finish only touches refs and setters

  // The call clock.
  useEffect(() => {
    if (phase !== "in_call") return;
    const t = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, [phase]);

  // Unmounted (signed out) during a call: leave it, then let go of the mic and camera.
  useEffect(
    () => () => {
      const id = callId.current;
      if (id && phaseRef.current !== "incoming") void endCall(id, "hangup", tabId.current, true).catch(() => {});
      cleanup();
    },
    [], // eslint-disable-line react-hooks/exhaustive-deps
  );

  // ── What is shown ─────────────────────────────────────────────────────────

  const toggleMute = () => {
    const m = !mutedRef.current;
    mutedRef.current = m;
    mic.current?.getAudioTracks().forEach((t) => {
      t.enabled = !m;
    });
    setMuted(m);
    sendState();
  };

  const fullScreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    else void panel.current?.requestFullscreen?.().catch(() => {});
  };

  const now = Date.now();
  const me = authId;
  const people: CallParticipant[] = (call?.participants ?? []).filter(
    (p) =>
      p.id !== me &&
      (p.status === "joined" || (p.status === "ringing" && now - (ringSeen.current.get(p.id) ?? now) < RINGING_SHOWN_MS)),
  );
  const onIt = (call?.participants ?? []).filter((p) => p.status === "joined" || p.status === "ringing");
  const inCall = phase === "in_call";
  const sharer = Object.entries(remote).find(([, s]) => s.screen)?.[0] ?? null;
  const anyVideo = camera || sharing || Object.values(remote).some((s) => s.video);
  const showVideo = inCall && anyVideo;
  const canShare = inCall && typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;
  const title = names(people.length ? people : (call?.participants ?? []).filter((p) => p.id !== me)) || "Call";
  const status =
    phase === "outgoing"
      ? "Calling…"
      : phase === "joining"
        ? "Joining…"
        : phase === "in_call"
          ? `${clock(now - (since ?? now))}${people.length > 1 ? ` · ${people.filter((p) => p.status === "joined").length + 1} people` : ""}${muted ? " · you're muted" : ""}`
          : note;

  const btn = "flex size-10 items-center justify-center rounded-full text-white shadow-sm";
  const roundBtn = (on: boolean) =>
    `flex size-10 items-center justify-center rounded-full border border-border ${
      on ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted"
    }`;

  const controls = (
    <div className="relative flex flex-wrap justify-end gap-2">
      <button type="button" className={roundBtn(muted)} aria-label={muted ? "Unmute" : "Mute"}
        title={muted ? "Unmute" : "Mute"} onClick={toggleMute}>
        {muted ? <MicOff className="size-4" /> : <Mic className="size-4" />}
      </button>
      <button type="button" className={roundBtn(camera)} aria-label={camera ? "Camera off" : "Camera on"}
        title={camera ? "Camera off" : "Camera on"} onClick={() => (camera ? cameraOff() : void cameraOn())}>
        {camera ? <Video className="size-4" /> : <VideoOff className="size-4" />}
      </button>
      {canShare ? (
        <button type="button" className={roundBtn(sharing)} aria-label={sharing ? "Stop sharing" : "Share screen"}
          disabled={!sharing && !!sharer}
          title={
            sharing
              ? "Stop sharing your screen"
              : sharer
                ? "Someone else is sharing their screen (one at a time)"
                : "Share your screen (or one window or tab)"
          }
          onClick={() => (sharing ? stopSharing() : void startSharing())}>
          {sharing ? <MonitorOff className="size-4" /> : <MonitorUp className="size-4" />}
        </button>
      ) : null}
      {inCall ? (
        <button type="button" className={roundBtn(adding)} aria-label="Add people"
          title={onIt.length >= MAX_CALL_PEOPLE ? `A call can have up to ${MAX_CALL_PEOPLE} people` : "Add people to the call"}
          disabled={onIt.length >= MAX_CALL_PEOPLE} onClick={() => setAdding(!adding)}>
          <UserPlus className="size-4" />
        </button>
      ) : null}
      {showVideo ? (
        <button type="button" className={roundBtn(big)} aria-label={big ? "Smaller" : "Bigger"}
          title={big ? "Smaller" : "Bigger (double-click the pictures for full screen)"} onClick={() => setBig(!big)}>
          {big ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
        </button>
      ) : null}
      <button type="button" className={`${btn} bg-destructive hover:bg-destructive/90`} aria-label="Leave the call" title="Leave the call"
        onClick={() => hangUp("hangup", null)}>
        <PhoneOff className="size-4" />
      </button>
      {adding && callId.current ? (
        <AddPeople
          callId={callId.current}
          onCall={onIt.map((p) => p.id)}
          room={MAX_CALL_PEOPLE - onIt.length}
          video={camera}
          onClose={() => setAdding(false)}
        />
      ) : null}
    </div>
  );

  /** One person's picture (or initials) on the call. */
  const tile = (p: CallParticipant | null, small: boolean) => {
    const self = p === null;
    const name = self ? "You" : p.name;
    const peer = self ? null : peers.current.get(p.id);
    const st = self ? myState() : remote[p.id];
    const ringing = !self && p.status === "ringing";
    const lost = peer?.link === "lost";
    const connecting = !self && !ringing && (!peer || peer.link === "connecting");
    const pic = self ? camera && !!selfView.current : !!(st?.video && peer?.video && !st.screen);
    return (
      <div key={self ? "me" : p.id}
        className={`relative overflow-hidden rounded-md bg-neutral-800 ${small ? "aspect-video w-28 shrink-0" : "aspect-video"}`}>
        {pic ? (
          <video ref={attach(self ? selfView.current : (peer?.video ?? null))}
            autoPlay playsInline muted className="size-full object-cover"
            style={self ? { transform: "scaleX(-1)" } : undefined} />
        ) : (
          <div className="flex size-full items-center justify-center">
            <div className={`flex items-center justify-center rounded-full bg-neutral-600 font-semibold text-neutral-100 ${
              small ? "size-8 text-xs" : "size-12 text-base"} ${ringing ? "animate-pulse" : ""}`}>
              {self ? "You" : initials(name)}
            </div>
          </div>
        )}
        <div className="absolute inset-x-1 bottom-1 flex items-center gap-1 truncate rounded bg-black/50 px-1.5 py-0.5 text-[11px] text-white">
          {st?.muted ? <MicOff className="size-3 shrink-0" /> : null}
          <span className="truncate">
            {name}
            {ringing ? " · ringing…" : lost ? " · can't connect" : connecting ? " · connecting…" : ""}
            {self && sharing ? " · sharing" : !self && st?.screen ? " · sharing" : ""}
          </span>
        </div>
      </div>
    );
  };

  const cols = (n: number) => (n <= 1 ? "grid-cols-1" : n <= 4 ? "grid-cols-2" : n <= 6 || !big ? "grid-cols-3" : "grid-cols-4");
  const sharerPeer = sharer ? peers.current.get(sharer) : null;
  const sharerName = sharer ? (call?.participants.find((p) => p.id === sharer)?.name ?? "Someone") : "";
  const width = big
    ? "w-[min(64rem,calc(100vw-2rem))]"
    : people.length + 1 <= 2
      ? "w-[min(26rem,calc(100vw-2rem))]"
      : people.length + 1 <= 4
        ? "w-[min(30rem,calc(100vw-2rem))]"
        : "w-[min(36rem,calc(100vw-2rem))]";

  return (
    <>
      {/* Everyone's sound, one hidden player per person. */}
      {[...peers.current.values()].map((p) =>
        p.audio ? <audio key={p.id} ref={attach(p.audio)} autoPlay className="hidden" /> : null,
      )}
      {showVideo ? (
        <div ref={panel} role="dialog" aria-label={`Call with ${title}`}
          className={`fixed bottom-4 right-4 z-[60] flex max-h-[calc(100vh-2rem)] flex-col overflow-hidden rounded-xl border border-border bg-card shadow-lg ${width}`}>
          <div className="flex items-center gap-2 px-3 py-2 text-xs">
            <span className="min-w-0 flex-1 truncate font-semibold text-foreground">{title}</span>
            <span className="shrink-0 text-muted-foreground">{status}</span>
          </div>
          <div className="min-h-0 flex-1 overflow-auto bg-neutral-900 p-1" onDoubleClick={fullScreen}>
            {sharer && sharerPeer?.video ? (
              <div className="flex flex-col gap-1">
                <div className="relative aspect-video bg-black">
                  <video ref={attach(sharerPeer.video)} autoPlay playsInline muted className="size-full object-contain" />
                  <div className="absolute left-2 top-2 flex items-center gap-1 rounded-md bg-black/60 px-2 py-0.5 text-xs text-white">
                    <MonitorUp className="size-3" /> {sharerName} is sharing their screen
                  </div>
                </div>
                <div className="flex gap-1 overflow-x-auto">
                  {tile(null, true)}
                  {people.map((p) => tile(p, true))}
                </div>
              </div>
            ) : (
              <div className={`grid gap-1 ${cols(people.length + 1)}`}>
                {tile(null, false)}
                {people.map((p) => tile(p, false))}
              </div>
            )}
          </div>
          {sharing ? (
            <div className="flex items-center gap-1 bg-destructive px-3 py-1 text-xs text-white">
              <MonitorUp className="size-3" /> You&apos;re sharing your screen
            </div>
          ) : null}
          <div className="p-2">{controls}</div>
        </div>
      ) : phase !== "idle" ? (
        <div role="dialog" aria-live="polite"
          aria-label={phase === "incoming" ? `Incoming call from ${from?.name ?? ""}` : `Call with ${title}`}
          className="fixed bottom-4 right-4 z-[60] w-[min(24rem,calc(100vw-2rem))] rounded-xl border border-border bg-card p-3 shadow-lg">
          {phase === "incoming" ? (
            <IncomingCall call={call} from={from} me={me} video={incomingVideo}
              onDecline={() => hangUp("decline", null)} onAccept={(v) => void accept(v)} btn={btn} />
          ) : (
            <>
              <div className="flex items-center gap-3">
                <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold text-primary">
                  {people.length > 1 ? people.length + 1 : initials(title)}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-foreground" title={title}>{title}</p>
                  <p className="text-xs text-muted-foreground">{status}</p>
                </div>
                {phase === "ended" ? (
                  <button type="button" className="text-muted-foreground" aria-label="Close" title="Close" onClick={() => setPhase("idle")}>
                    <X className="size-4" />
                  </button>
                ) : phase === "outgoing" || phase === "joining" ? (
                  <button type="button" className={`${btn} bg-destructive hover:bg-destructive/90`} aria-label="Cancel" title="Cancel"
                    onClick={() => hangUp(phase === "outgoing" ? "cancel" : "hangup", null)}>
                    <PhoneOff className="size-4" />
                  </button>
                ) : null}
              </div>
              {inCall && people.length > 1 ? (
                <ul className="mt-2 flex flex-wrap gap-1">
                  {people.map((p) => {
                    const st = remote[p.id];
                    const lost = peers.current.get(p.id)?.link === "lost";
                    return (
                      <li key={p.id}
                        className={`flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] ${
                          p.status === "ringing" ? "animate-pulse text-muted-foreground" : "text-foreground"}`}>
                        {st?.muted ? <MicOff className="size-3" /> : null}
                        {p.name}
                        {p.status === "ringing" ? " · ringing" : lost ? " · can't connect" : ""}
                      </li>
                    );
                  })}
                </ul>
              ) : null}
              {inCall ? <div className="mt-2">{controls}</div> : null}
            </>
          )}
        </div>
      ) : missed ? (
        <div className="fixed bottom-4 right-4 z-[60] flex w-[min(20rem,calc(100vw-2rem))] items-center gap-3 rounded-xl border border-border bg-card p-3 text-sm shadow-lg">
          <PhoneIncoming className="size-4 shrink-0 text-destructive" />
          <span className="min-w-0 flex-1 truncate">Missed call from {missed.name}</span>
          <button type="button" className="text-xs font-medium text-primary underline" onClick={() => void start([missed], false)}>
            Call back
          </button>
          <button type="button" className="text-muted-foreground" aria-label="Dismiss" title="Dismiss" onClick={() => setMissed(null)}>
            <X className="size-4" />
          </button>
        </div>
      ) : null}
    </>
  );
}

/** The ringing card: who is calling (or adding you), who else is on the call. */
function IncomingCall({
  call,
  from,
  me,
  video,
  onDecline,
  onAccept,
  btn,
}: {
  call: VoiceCall | null;
  from: CallPerson | null;
  me: string;
  video: boolean;
  onDecline: () => void;
  onAccept: (video: boolean) => void;
  btn: string;
}) {
  const on = (call?.participants ?? []).filter((p) => p.status === "joined" && p.id !== me);
  const also = on.filter((p) => p.id !== from?.id);
  const adding = call?.status === "answered";
  const name = from?.name ?? "Someone";
  return (
    <div className="flex items-center gap-3">
      <div className="flex size-10 shrink-0 animate-pulse items-center justify-center rounded-full bg-primary/10 text-primary">
        {video ? <Video className="size-5" /> : <PhoneIncoming className="size-5" />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-foreground">{name}</p>
        <p className="text-xs text-muted-foreground">
          {adding ? "is adding you to a call" : video ? "is video calling you" : "is calling you"}
          {also.length ? ` with ${names(also)}` : ""}
        </p>
      </div>
      <div className="flex gap-2">
        <button type="button" className={`${btn} bg-destructive hover:bg-destructive/90`} aria-label="Decline" title="Decline" onClick={onDecline}>
          <PhoneOff className="size-4" />
        </button>
        <button type="button" className={`${btn} bg-emerald-600 hover:bg-emerald-700`} aria-label="Accept with sound only"
          title="Accept (sound only)" onClick={() => onAccept(false)}>
          <Phone className="size-4" />
        </button>
        <button type="button" className={`${btn} bg-emerald-600 hover:bg-emerald-700`} aria-label="Accept with video"
          title="Accept with video" onClick={() => onAccept(true)}>
          <Video className="size-4" />
        </button>
      </div>
    </div>
  );
}
