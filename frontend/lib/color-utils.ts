/**
 * Hex → OKLch color conversion.
 * Used to inject dynamic brand colors as CSS variables (which use OKLch throughout).
 *
 * Pipeline: hex → linear sRGB → XYZ D65 → OKLab → OKLch
 * Reference: https://bottosson.github.io/posts/oklab/
 */

function hexToLinearRGB(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  const r = parseInt(h.substring(0, 2), 16) / 255;
  const g = parseInt(h.substring(2, 4), 16) / 255;
  const b = parseInt(h.substring(4, 6), 16) / 255;

  // Gamma decode (sRGB linearization)
  const lin = (c: number) =>
    c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;

  return [lin(r), lin(g), lin(b)];
}

function linearRGBToOKLab(r: number, g: number, b: number): [number, number, number] {
  // Linear RGB → LMS (Oklab M1 matrix)
  const l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b;
  const m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b;
  const s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b;

  // Cube root
  const l_ = Math.cbrt(l);
  const m_ = Math.cbrt(m);
  const s_ = Math.cbrt(s);

  // LMS → OKLab (Oklab M2 matrix)
  return [
    0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
    1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
    0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
  ];
}

function sig(n: number, digits = 4): number {
  if (n === 0) return 0;
  const d = Math.ceil(Math.log10(Math.abs(n)));
  const pow = 10 ** (digits - d);
  return Math.round(n * pow) / pow;
}

/** Convert a hex color string (e.g. "#ef5425") to an OKLch CSS value string. */
export function hexToOklch(hex: string): string {
  if (!hex || !hex.startsWith("#") || hex.length < 7) return hex;

  const [r, g, b] = hexToLinearRGB(hex);
  const [L, a, ab] = linearRGBToOKLab(r, g, b);

  const C = Math.sqrt(a * a + ab * ab);
  const H = (Math.atan2(ab, a) * 180) / Math.PI;
  const hue = H < 0 ? H + 360 : H;

  return `oklch(${sig(L, 3)} ${sig(C, 3)} ${Math.round(hue)})`;
}

export type BrandColors = {
  primary: string;
  secondary: string;
  accent: string;
};
