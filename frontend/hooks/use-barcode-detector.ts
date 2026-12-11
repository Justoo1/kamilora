"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Camera scanning through the browser's own `BarcodeDetector` (NAP-190).
 *
 * **No library, deliberately.** ZXing and friends cost 200kB+ of WASM to do
 * what Chrome, Edge and Android Chrome already do natively and faster.
 *
 * The consequence, taken knowingly: **iPhone and iPad get no camera scanning**,
 * because Safari does not implement `BarcodeDetector`. iOS keeps the keyboard
 * box and USB scanners, which is the majority of real warehouse scanning
 * anyway. That is why {@link useBarcodeDetector} reports `supported` and the
 * caller must hide the button entirely rather than show one that fails — a
 * greyed control with an unexplained error is worse than no control.
 *
 * `BarcodeDetector` also needs a **secure context**, so it silently vanishes on
 * a LAN deployment served over plain HTTP. Same handling: no button.
 */

/** Enough of the spec to use it; TypeScript's DOM lib does not ship these. */
interface DetectedBarcode {
  rawValue: string;
}
interface BarcodeDetectorLike {
  detect(source: CanvasImageSource): Promise<DetectedBarcode[]>;
}
type BarcodeDetectorCtor = new (options?: {
  formats?: string[];
}) => BarcodeDetectorLike;

/** The 1D symbologies warehouse labels actually use, plus QR.
 *
 *  Narrowed on purpose: an unrestricted detector will happily read a stray
 *  PDF417 off a driving licence left on the bench. */
const FORMATS = [
  "code_128",
  "code_39",
  "ean_13",
  "ean_8",
  "upc_a",
  "upc_e",
  "itf",
  "qr_code",
];

function ctor(): BarcodeDetectorCtor | null {
  if (typeof window === "undefined") return null;
  const found = (window as unknown as Record<string, unknown>).BarcodeDetector;
  return typeof found === "function" ? (found as BarcodeDetectorCtor) : null;
}

/** Does this browser have it at all? Safe on the server and in jsdom. */
export function barcodeCameraSupported(): boolean {
  return (
    ctor() !== null &&
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getUserMedia === "function"
  );
}

export type CameraState = "idle" | "starting" | "scanning" | "error";

export function useBarcodeDetector({
  onDetected,
}: {
  /** Fired once per successful read. The hook stops itself first — scan,
   *  confirm, scan again is the flow, not a continuous feed. */
  onDetected: (code: string) => void;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const frameRef = useRef<number | null>(null);
  const runningRef = useRef(false);
  const [state, setState] = useState<CameraState>("idle");
  const [error, setError] = useState<string | null>(null);

  // Held in a ref so the decode loop never closes over a stale callback — the
  // loop outlives several renders of whatever is using it.
  const onDetectedRef = useRef(onDetected);
  useEffect(() => {
    onDetectedRef.current = onDetected;
  }, [onDetected]);

  const stop = useCallback(() => {
    runningRef.current = false;
    if (frameRef.current !== null) {
      cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
    }
    // Every track, not just the first: leaving one open leaves the camera
    // light on, which reads as the app watching the room.
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setState("idle");
  }, []);

  const start = useCallback(async () => {
    const Detector = ctor();
    if (!Detector) {
      setState("error");
      setError("This browser cannot scan with the camera.");
      return;
    }

    setState("starting");
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        // The rear camera — nobody scans a shelf with the selfie lens.
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;
      const video = videoRef.current;
      if (!video) {
        // The sheet closed while permission was being decided.
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
        setState("idle");
        return;
      }
      video.srcObject = stream;
      await video.play();

      const detector = new Detector({ formats: FORMATS });
      runningRef.current = true;
      setState("scanning");

      const tick = async () => {
        if (!runningRef.current || !videoRef.current) return;
        try {
          const hits = await detector.detect(videoRef.current);
          const code = hits[0]?.rawValue?.trim();
          if (code) {
            // Stop before handing it over. Leaving the loop running would fire
            // the same label five more times while the caller is still saving.
            stop();
            onDetectedRef.current(code);
            return;
          }
        } catch {
          // A frame that cannot be decoded is the normal case, not an error —
          // most frames are blur and shelf. Keep going.
        }
        if (runningRef.current) {
          frameRef.current = requestAnimationFrame(() => void tick());
        }
      };
      frameRef.current = requestAnimationFrame(() => void tick());
    } catch (err) {
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      setState("error");
      // A denied permission is the one failure worth explaining, because the
      // fix is in the browser rather than in the app and the raw
      // "NotAllowedError" tells an operator nothing.
      const denied =
        err instanceof DOMException &&
        (err.name === "NotAllowedError" || err.name === "SecurityError");
      setError(
        denied
          ? "Camera access was blocked. Allow it for this site in your browser's address-bar settings, then try again."
          : err instanceof Error && err.name === "NotFoundError"
            ? "No camera was found on this device."
            : "The camera could not be started. Use the scan box instead.",
      );
    }
  }, [stop]);

  // A backgrounded tab loses the camera anyway, and some browsers throw rather
  // than say so. Stop first and let the operator restart deliberately.
  useEffect(() => {
    const onHidden = () => {
      if (document.visibilityState === "hidden") stop();
    };
    document.addEventListener("visibilitychange", onHidden);
    return () => document.removeEventListener("visibilitychange", onHidden);
  }, [stop]);

  // Unmounting with the stream open is the other way to leave the light on.
  useEffect(() => stop, [stop]);

  return { videoRef, state, error, start, stop };
}
