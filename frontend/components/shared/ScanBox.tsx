"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Camera,
  Check,
  Loader2,
  ScanLine,
  Undo2,
  X,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { resolveScan, type ScanResult } from "@/lib/inventory";
import {
  barcodeCameraSupported,
  useBarcodeDetector,
} from "@/hooks/use-barcode-detector";

/** One thing that happened, kept so the operator can look back without
 *  looking away from the goods. */
export interface ScanEvent {
  id: number;
  code: string;
  ok: boolean;
  message: string;
}

/**
 * A barcode scanner is a keyboard (NAP-187).
 *
 * It types the code and presses Enter. So this is an input that submits on
 * Enter and nothing more — no device API, no permissions.
 *
 * **Never debounce on a timer.** Scanners type fast and finish with Enter; a
 * timer would split one code into two or merge two into one.
 *
 * **Focus is the whole UX.** The operator's eyes are on the shelf, not the
 * screen. The box takes focus back after every scan — including after an
 * error, which is exactly when a lesser implementation drops it and the next
 * three scans go into the void.
 *
 * The camera (NAP-190) is a second way in to the same submit path, offered only
 * where the browser actually has `BarcodeDetector`. Where it does not — iOS
 * Safari, or any page served over plain HTTP — no button appears at all, rather
 * than one that fails when pressed.
 */
export function ScanBox({
  onResolved,
  onUndo,
  disabled = false,
  placeholder = "Scan a barcode…",
  hint,
  large = false,
}: {
  /** Return a line of feedback to show, or throw to show the error. */
  onResolved: (result: ScanResult) => Promise<string> | string;
  onUndo?: () => Promise<void> | void;
  disabled?: boolean;
  placeholder?: string;
  hint?: string;
  /** Warehouse mode (NAP-191): 16px text and 44px targets.
   *
   *  The font size is not cosmetic — iOS Safari zooms the whole page when an
   *  input under 16px takes focus, so at 14px the layout jumps on every single
   *  scan of a receiving run. */
  large?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [events, setEvents] = useState<ScanEvent[]>([]);
  const nextId = useRef(0);
  const [cameraOpen, setCameraOpen] = useState(false);
  /* Codes read while an earlier one is still resolving. Refs rather than state
     because the drain loop reads them between awaits, where a state value
     would be the one captured at the start of the run. */
  const queue = useRef<string[]>([]);
  const draining = useRef(false);

  // Read once per mount. It cannot change while the page is open, and calling
  // it during render would differ between server and client.
  const [cameraSupported, setCameraSupported] = useState(false);
  useEffect(() => setCameraSupported(barcodeCameraSupported()), []);

  const refocus = useCallback(() => {
    // Twice, deliberately. The immediate call covers the ordinary case; the
    // deferred one covers a re-render of the row that just changed, which
    // would otherwise drop focus a frame later.
    inputRef.current?.focus();
    if (typeof requestAnimationFrame !== "function") return;
    requestAnimationFrame(() => {
      /* Only if nothing else has claimed focus in the meantime.
         
         The deferred call exists to survive a re-render, not to outrank the
         operator — and it fires a frame after whatever prompted it, which is
         long enough for a click to have landed somewhere else. Ungated, it
         reaches past every guard on the blur path and takes the caret back
         anyway. `body` means focus went nowhere, which is the case worth
         reclaiming. */
      const active = document.activeElement;
      if (active && active !== document.body && active !== inputRef.current) {
        return;
      }
      inputRef.current?.focus();
    });
  }, []);

  useEffect(() => {
    if (!disabled) refocus();
  }, [disabled, refocus]);

  function push(code: string, ok: boolean, message: string) {
    setEvents((prev) => [
      { id: nextId.current++, code, ok, message },
      ...prev.slice(0, 4),
    ]);
  }

  /** One path for both ways in. The camera hands a code straight here rather
   *  than typing it into the box, so a read cannot be lost to a re-render
   *  between the decode and the submit.
   *
   *  **Scans queue; they are never dropped.** Every resolve is a network round
   *  trip, and an operator working a pallet does not wait for it — the gun
   *  types the next code the moment it reads one. This used to answer a scan
   *  arriving mid-flight with `if (busy) return`, so the second box went past
   *  uncounted while the scanner beeped exactly as it does on success. Nothing
   *  on screen said so, and the beep comes from the device rather than from us,
   *  so there was no way to notice except by counting the pallet twice.
   *
   *  FIFO, and one failure does not stop the rest: a code the server does not
   *  know is reported and the queue carries on. */
  async function submit(scanned?: string) {
    const code = (scanned ?? value).trim();
    if (!code) return;
    setValue("");

    queue.current.push(code);
    if (draining.current) return;

    draining.current = true;
    setBusy(true);
    try {
      while (queue.current.length > 0) {
        const next = queue.current.shift() as string;
        try {
          const result = await resolveScan(next);
          const message = await onResolved(result);
          push(next, true, message);
        } catch (err) {
          push(
            next,
            false,
            err instanceof Error ? err.message : "That code did not work.",
          );
        }
      }
    } finally {
      draining.current = false;
      setBusy(false);
      refocus();
    }
  }

  return (
    <div className="rounded-xl border border-border bg-muted/20 p-3">
      <div className="flex items-center gap-2">
        <ScanLine className="size-4 shrink-0 text-muted-foreground" />
        <Input
          ref={inputRef}
          aria-label="Scan a barcode"
          value={value}
          /* `busy` deliberately absent. A disabled input takes no keystrokes
             and holds no focus, so disabling it for the length of a round trip
             threw away whatever the gun typed during it. `disabled` here is the
             caller saying the document itself is closed, which is different. */
          disabled={disabled}
          placeholder={placeholder}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void submit();
            }
          }}
          /* Keep focus if it went nowhere; let it go if the operator aimed at
             something.
             
             `relatedTarget` names the element taking focus. Reclaiming
             unconditionally made every other field on the page untypeable: a
             click into Batch / Serial blurred this box, this box grabbed the
             caret back a frame later, and the operator's batch number arrived
             here instead. A scan box that eats the form it sits above is worse
             than one that occasionally needs clicking again.

             Null means focus was lost to nothing — clicking blank space, or a
             re-render dropping it — which is the accident this was for. */
          onBlur={(e) => {
            if (disabled || e.relatedTarget) return;
            refocus();
          }}
          className={cn(
            "font-mono",
            // `md:text-base` is not redundant: the shared Input carries
            // `md:text-sm`, which would drop an iPad back to 14px at its 768px
            // width and zoom the page on every scan. Phones never reach `md`
            // and were fine either way; tablets are the ones this saves.
            large ? "h-12 text-base md:text-base" : "h-9 text-sm",
          )}
        />
        {/* Only where the browser really has it (NAP-190). iOS Safari and any
            page served over plain HTTP get the keyboard box and nothing else,
            which is honest — a button that always errors is worse. */}
        {cameraSupported && (
          <button
            type="button"
            onClick={() => setCameraOpen(true)}
            disabled={disabled || busy}
            className={cn(
              "inline-flex shrink-0 items-center gap-1 rounded-md border border-border text-muted-foreground hover:text-foreground disabled:opacity-50",
              large ? "size-12 justify-center" : "px-2 py-1.5 text-xs",
            )}
          >
            <Camera className={large ? "size-5" : "size-3.5"} />
            {!large && "Camera"}
          </button>
        )}
        {onUndo && events.length > 0 && (
          <button
            type="button"
            onClick={() => void onUndo()}
            disabled={disabled || busy}
            aria-label="Undo last"
            className={cn(
              "inline-flex shrink-0 items-center gap-1 rounded-md border border-border text-muted-foreground hover:text-foreground disabled:opacity-50",
              // 44px minimum on the floor — including undo, which is the one a
              // gloved mis-tap most wants to reach.
              large ? "size-12 justify-center" : "px-2 py-1.5 text-xs",
            )}
          >
            <Undo2 className={large ? "size-5" : "size-3.5"} />
            {!large && "Undo last"}
          </button>
        )}
      </div>

      {hint && (
        <p
          className={cn(
            "mt-2 text-muted-foreground",
            large ? "text-sm" : "text-[11px]",
          )}
        >
          {hint}
        </p>
      )}

      {cameraOpen && (
        <CameraSheet
          onClose={() => setCameraOpen(false)}
          onCode={(code) => {
            setCameraOpen(false);
            void submit(code);
          }}
        />
      )}

      {events.length > 0 && (
        <ul className="mt-2 space-y-1">
          {events.map((event) => (
            <li
              key={event.id}
              className={cn(
                "flex items-start gap-1.5",
                large ? "text-sm" : "text-xs",
                event.ok ? "text-muted-foreground" : "text-destructive",
              )}
            >
              {event.ok ? (
                <Check className="mt-0.5 size-3 shrink-0" />
              ) : (
                <AlertCircle className="mt-0.5 size-3 shrink-0" />
              )}
              <span>
                <span className="font-mono">{event.code}</span> — {event.message}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}


/**
 * The camera sheet. Mounted only while open, so the hook's cleanup runs on
 * close and the stream cannot outlive it (NAP-190).
 */
function CameraSheet({
  onClose,
  onCode,
}: {
  onClose: () => void;
  onCode: (code: string) => void;
}) {
  const { videoRef, state, error, start, stop } = useBarcodeDetector({
    onDetected: onCode,
  });

  // Start on mount rather than behind a second press: the operator already
  // pressed Camera, and asking twice for the same thing is friction.
  useEffect(() => {
    void start();
  }, [start]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        stop();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stop, onClose]);

  function close() {
    stop();
    onClose();
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/70" onClick={close} />
      <div className="relative z-10 w-full max-w-sm rounded-2xl border border-border bg-card p-4 mx-4 shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-foreground">
            Point at the barcode
          </h2>
          <button
            type="button"
            onClick={close}
            aria-label="Close the camera"
            className="flex size-7 items-center justify-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="relative overflow-hidden rounded-xl bg-black aspect-[4/3]">
          <video
            ref={videoRef}
            playsInline
            muted
            className="size-full object-cover"
          />
          {state === "scanning" && (
            // A frame to aim with. Purely visual — the detector reads the whole
            // frame, so a code outside the box still resolves.
            <div className="pointer-events-none absolute inset-x-6 inset-y-1/3 rounded-lg border-2 border-white/70" />
          )}
          {state === "starting" && (
            <div className="absolute inset-0 flex items-center justify-center text-white">
              <Loader2 className="size-5 animate-spin" />
            </div>
          )}
        </div>

        {error ? (
          <p className="mt-3 flex items-start gap-1.5 text-xs text-destructive">
            <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
            {error}
          </p>
        ) : (
          <p className="mt-3 text-[11px] text-muted-foreground">
            One scan at a time — it closes as soon as it reads a code.
          </p>
        )}
      </div>
    </div>
  );
}
