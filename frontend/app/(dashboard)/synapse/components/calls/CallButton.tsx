"use client";

import { useState } from "react";
import { Phone, Users, Video, X } from "lucide-react";

import { MAX_CALL_PEOPLE, callPeople, callPerson } from "@/lib/voice-calls";
import { PRODUCT_NAME } from "@/lib/product";

const cls =
  "flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50";

type Who = { id: string; full_name: string | null; email: string | null; picture?: string | null };

const nameOf = (p: Who) => (p.full_name ?? "").trim() || p.email || "this person";

/** Voice and video call buttons (owner, 2026-12-02): ring the person in every Kamilora tab they have open.
 *  Either way the camera can be switched on or off, the screen shared, and people added, during the call. */
export function CallButton({ person, online }: { person: Who; online: boolean }) {
  const name = nameOf(person);
  const who = { id: person.id, name, picture: person.picture ?? null };
  const offline = `${name} isn't online in ${PRODUCT_NAME}, so a call can't ring`;
  return (
    <>
      <button type="button" onClick={() => callPerson(who)} disabled={!online} className={cls}
        aria-label={`Call ${name}`} title={online ? `Call ${name}` : offline}>
        <Phone className="size-3.5" /> Call
      </button>
      <button type="button" onClick={() => callPerson(who, true)} disabled={!online} className={cls}
        aria-label={`Video call ${name}`} title={online ? `Video call ${name}` : offline}>
        <Video className="size-3.5" /> Video
      </button>
    </>
  );
}

/** Call a group chat's members who are online (owner, 2026-12-02): up to ten people on a call, so
 *  when more are online you choose who. */
export function GroupCallButton({ members, me, online }: { members: Who[]; me: string; online: { has(id: string): boolean } }) {
  const [open, setOpen] = useState(false);
  const here = members.filter((m) => m.id !== me && online.has(m.id));
  const [chosen, setChosen] = useState<string[]>([]);
  const max = MAX_CALL_PEOPLE - 1;

  const openPicker = () => {
    setChosen(here.slice(0, max).map((m) => m.id));
    setOpen(true);
  };
  const go = (video: boolean) => {
    const people = here.filter((m) => chosen.includes(m.id)).map((m) => ({ id: m.id, name: nameOf(m), picture: m.picture ?? null }));
    setOpen(false);
    if (people.length) callPeople(people, video);
  };
  const toggle = (id: string) =>
    setChosen(chosen.includes(id) ? chosen.filter((x) => x !== id) : chosen.length < max ? [...chosen, id] : chosen);

  return (
    <div className="relative">
      <button type="button" onClick={() => (open ? setOpen(false) : openPicker())} disabled={!here.length} className={cls}
        title={here.length ? "Call members who are online" : `Nobody else in this chat is online in ${PRODUCT_NAME}`}>
        <Users className="size-3.5" /> Call group
      </button>
      {open ? (
        <div role="dialog" aria-label="Call members"
          className="absolute right-0 top-full z-30 mt-1 w-64 rounded-lg border border-border bg-card p-2 text-sm shadow-lg">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs text-muted-foreground">Online now · up to {max} people</span>
            <button type="button" className="text-muted-foreground" aria-label="Close" title="Close" onClick={() => setOpen(false)}>
              <X className="size-4" />
            </button>
          </div>
          <ul className="max-h-56 overflow-y-auto">
            {here.map((m) => (
              <li key={m.id}>
                <label className="flex items-center gap-2 rounded px-1 py-1 hover:bg-muted/50">
                  <input type="checkbox" checked={chosen.includes(m.id)} onChange={() => toggle(m.id)}
                    disabled={!chosen.includes(m.id) && chosen.length >= max} />
                  <span className="truncate">{nameOf(m)}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-2 flex gap-2">
            <button type="button" className={cls} disabled={!chosen.length} onClick={() => go(false)}>
              <Phone className="size-3.5" /> Call
            </button>
            <button type="button" className={cls} disabled={!chosen.length} onClick={() => go(true)}>
              <Video className="size-3.5" /> Video
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
