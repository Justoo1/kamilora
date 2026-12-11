"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { KeyRound, Loader2 } from "lucide-react";

import { getMyRoomPin, removeMyRoomPin, setMyRoomPin } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, inputCls } from "./parts";

// My room PIN: 6 digits for recording tasks on a room screen when I don't have
// my phone. Never my e-signature PIN (the server refuses it), never shown again.

export function RoomPinButton() {
  const [open, setOpen] = useState(false);
  const { data } = useQuery({ queryKey: queryKeys.facility.myRoomPin(), queryFn: getMyRoomPin });
  return (
    <>
      <button
        type="button"
        className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted/50"
        title="Your 6-digit PIN for room screens"
        onClick={() => setOpen(true)}
      >
        <KeyRound className="size-3.5" /> Room PIN{data ? (data.has_pin ? "" : " (not set)") : ""}
      </button>
      {open ? <RoomPinDialog hasPin={!!data?.has_pin} setAt={data?.set_at ?? null} onClose={() => setOpen(false)} /> : null}
    </>
  );
}

function RoomPinDialog({ hasPin, setAt, onClose }: { hasPin: boolean; setAt: string | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const done = (msg: string) => {
    void qc.invalidateQueries({ queryKey: queryKeys.facility.myRoomPin() });
    toast(msg);
    onClose();
  };
  const save = useMutation({
    mutationFn: () => setMyRoomPin(pin),
    onSuccess: () => done("Saved: your room PIN is set."),
    onError: (e) => setError(fieldErrorsFrom(e).pin ?? formErrorFrom(e, "Couldn't save the PIN.")),
  });
  const remove = useMutation({
    mutationFn: removeMyRoomPin,
    onSuccess: () => done("Your room PIN is removed."),
    onError: (e) => setError(formErrorFrom(e, "Couldn't remove the PIN.")),
  });
  function submit() {
    if (!/^\d{6}$/.test(pin)) return setError("Room PIN must be 6 digits.");
    if (pin !== again) return setError("The two PINs don't match.");
    setError(null);
    save.mutate();
  }
  const pinInput = (label: string, value: string, set: (v: string) => void) => (
    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      <input
        type="password"
        inputMode="numeric"
        autoComplete="new-password"
        pattern="[0-9]*"
        maxLength={6}
        aria-label={label}
        className={`${inputCls} w-40 tracking-[0.4em]`}
        value={value}
        onChange={(e) => {
          set(e.target.value.replace(/\D/g, "").slice(0, 6));
          setError(null);
        }}
      />
    </label>
  );
  return (
    <Modal open onClose={onClose} title="Room PIN">
      <div className="flex flex-col gap-4 text-sm">
        <p className="text-muted-foreground">
          For recording your tasks on a room screen when you don&apos;t have your phone. It works only on room screens
          and must not be your e-signature PIN. Five wrong tries lock it for 15 minutes.
        </p>
        {hasPin ? (
          <p className="text-xs text-muted-foreground">
            Set{setAt ? ` ${formatDateTime(setAt)}` : ""}. Enter a new one to change it.
          </p>
        ) : null}
        <div className="flex flex-wrap gap-4">
          {pinInput("New PIN (6 digits)", pin, setPin)}
          {pinInput("Again", again, setAgain)}
        </div>
        {error ? <p className="text-sm text-destructive">{error}</p> : null}
      </div>
      <div className="mt-5 flex flex-wrap justify-between gap-2">
        <div>
          {hasPin ? (
            <button type="button" className={BUTTON_SECONDARY} disabled={remove.isPending} onClick={() => remove.mutate()}>
              Remove my PIN
            </button>
          ) : null}
        </div>
        <div className="flex gap-2">
          <button type="button" className={BUTTON_SECONDARY} onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className={BUTTON_PRIMARY}
            disabled={pin.length !== 6 || again.length !== 6 || save.isPending}
            title={pin.length !== 6 || again.length !== 6 ? "Enter the 6 digits twice." : undefined}
            onClick={submit}
          >
            {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
            Save
          </button>
        </div>
      </div>
    </Modal>
  );
}
