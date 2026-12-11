import localFont from "next/font/local";

// Self-hosted (no external font-src, matching the CSP) signature-style
// typefaces offered in the SignaturePad's "Type" mode font picker.
export const dancingScript = localFont({
  src: "./signature/dancing-script.woff2",
  display: "swap",
});
export const pacifico = localFont({
  src: "./signature/pacifico.woff2",
  display: "swap",
});
export const sacramento = localFont({
  src: "./signature/sacramento.woff2",
  display: "swap",
});
export const greatVibes = localFont({
  src: "./signature/great-vibes.woff2",
  display: "swap",
});
export const caveat = localFont({
  src: "./signature/caveat.woff2",
  display: "swap",
});

export interface SignatureFontOption {
  id: string;
  label: string;
  family: string;
}

export const SIGNATURE_FONTS: SignatureFontOption[] = [
  { id: "dancing-script", label: "Dancing Script", family: dancingScript.style.fontFamily },
  { id: "great-vibes", label: "Great Vibes", family: greatVibes.style.fontFamily },
  { id: "sacramento", label: "Sacramento", family: sacramento.style.fontFamily },
  { id: "pacifico", label: "Pacifico", family: pacifico.style.fontFamily },
  { id: "caveat", label: "Caveat", family: caveat.style.fontFamily },
];
