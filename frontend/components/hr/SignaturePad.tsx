"use client";

import { useEffect, useRef, useState } from "react";
import { Eraser } from "lucide-react";

import { cn } from "@/lib/utils";
import { SIGNATURE_FONTS } from "@/app/fonts/signature-fonts";

/**
 * A canvas signature pad. Calls `onChange` with a base64 PNG data URL while the
 * user draws (or types their name), or `null` when cleared. Backed by an HTML
 * canvas; no dependencies.
 */
export function SignaturePad({
  onChange,
  height = 160,
}: {
  onChange: (dataUrl: string | null) => void;
  height?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const [hasInk, setHasInk] = useState(false);
  const [mode, setMode] = useState<"draw" | "type">("draw");
  const [typedName, setTypedName] = useState("");
  const [fontId, setFontId] = useState(SIGNATURE_FONTS[0].id);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ratio = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * ratio;
    canvas.height = rect.height * ratio;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.scale(ratio, ratio);
      ctx.lineWidth = 2;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#0f172a";
    }
  }, []);

  // Warm the font cache so the first keystroke in Type mode already measures
  // and paints with the real glyphs instead of a fallback font.
  useEffect(() => {
    SIGNATURE_FONTS.forEach((f) => {
      document.fonts?.load(`42px ${f.family}`).catch(() => {});
    });
  }, []);

  function canvasCssSize() {
    const canvas = canvasRef.current;
    const ratio = window.devicePixelRatio || 1;
    return {
      width: (canvas?.width ?? 0) / ratio,
      height: (canvas?.height ?? 0) / ratio,
    };
  }

  function point(e: React.PointerEvent<HTMLCanvasElement>) {
    const rect = canvasRef.current!.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  function start(e: React.PointerEvent<HTMLCanvasElement>) {
    if (mode !== "draw") return;
    e.preventDefault();
    const ctx = canvasRef.current?.getContext("2d");
    if (!ctx) return;
    drawing.current = true;
    const { x, y } = point(e);
    ctx.beginPath();
    ctx.moveTo(x, y);
  }

  function move(e: React.PointerEvent<HTMLCanvasElement>) {
    if (mode !== "draw" || !drawing.current) return;
    const ctx = canvasRef.current?.getContext("2d");
    if (!ctx) return;
    const { x, y } = point(e);
    ctx.lineTo(x, y);
    ctx.stroke();
  }

  function end() {
    if (mode !== "draw" || !drawing.current) return;
    drawing.current = false;
    setHasInk(true);
    onChange(canvasRef.current?.toDataURL("image/png") ?? null);
  }

  function clear() {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (canvas && ctx) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    setTypedName("");
    setHasInk(false);
    onChange(null);
  }

  // Rasterize the typed name onto the canvas in the selected signature font,
  // shrinking to fit if it's too wide, so the stored signature is a normal
  // PNG data URL — same contract as a drawn signature, no backend changes.
  function renderTypedName(name: string, selectedFontId: string) {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const { width, height: cssHeight } = canvasCssSize();
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const trimmed = name.trim();
    if (!trimmed) {
      setHasInk(false);
      onChange(null);
      return;
    }

    const family =
      SIGNATURE_FONTS.find((f) => f.id === selectedFontId)?.family ??
      SIGNATURE_FONTS[0].family;
    const maxWidth = width * 0.9;
    let fontSize = Math.min(56, cssHeight * 0.5);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#0f172a";
    do {
      ctx.font = `${fontSize}px ${family}`;
      if (ctx.measureText(trimmed).width <= maxWidth || fontSize <= 14) break;
      fontSize -= 2;
    } while (fontSize > 14);
    ctx.fillText(trimmed, width / 2, cssHeight / 2);

    setHasInk(true);
    onChange(canvas.toDataURL("image/png"));
  }

  function handleTypedNameChange(value: string) {
    setTypedName(value);
    renderTypedName(value, fontId);
  }

  function handleFontChange(id: string) {
    setFontId(id);
    if (typedName.trim()) renderTypedName(typedName, id);
  }

  function switchMode(next: "draw" | "type") {
    if (next === mode) return;
    setMode(next);
    setTypedName("");
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (canvas && ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
    setHasInk(false);
    onChange(null);
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
        {(["draw", "type"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => switchMode(m)}
            className={cn(
              "rounded-md px-3 py-1 text-xs font-medium transition-colors",
              mode === m
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {m === "draw" ? "Draw" : "Type"}
          </button>
        ))}
      </div>

      {mode === "type" && (
        <>
          <input
            type="text"
            value={typedName}
            onChange={(e) => handleTypedNameChange(e.target.value)}
            placeholder="Type your full name"
            className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          <div className="flex flex-wrap gap-1.5">
            {SIGNATURE_FONTS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => handleFontChange(f.id)}
                className={cn(
                  "rounded-lg border px-3 py-1.5 text-lg leading-none transition-colors",
                  fontId === f.id
                    ? "border-primary bg-primary/5 text-foreground"
                    : "border-border text-muted-foreground hover:text-foreground",
                )}
                style={{ fontFamily: f.family }}
                title={f.label}
              >
                Aa
              </button>
            ))}
          </div>
        </>
      )}

      <div className="relative rounded-lg border border-input bg-background">
        <canvas
          ref={canvasRef}
          style={{ height, width: "100%", touchAction: "none" }}
          className={cn("block rounded-lg", mode === "draw" && "cursor-crosshair")}
          onPointerDown={start}
          onPointerMove={move}
          onPointerUp={end}
          onPointerLeave={end}
        />
        {!hasInk && (
          <span className="pointer-events-none absolute inset-0 flex items-center justify-center text-xs text-muted-foreground">
            {mode === "draw" ? "Sign here" : "Your typed signature will appear here"}
          </span>
        )}
      </div>
      <button
        type="button"
        onClick={clear}
        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
      >
        <Eraser className="size-3" />
        Clear
      </button>
    </div>
  );
}
