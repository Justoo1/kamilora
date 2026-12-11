import type { BrandColors } from "./color-utils";

export type BrandPreset = BrandColors & { name: string };

export const BRAND_PRESETS: Record<string, BrandPreset> = {
  default: {
    name: "Default",
    primary: "#ef5425",
    secondary: "#f0ebe8",
    accent: "#fde8df",
  },
  "blue-branch": {
    name: "Blue Branch",
    primary: "#2563eb",
    secondary: "#eff6ff",
    accent: "#dbeafe",
  },
  "green-branch": {
    name: "Green Branch",
    primary: "#16a34a",
    secondary: "#f0fdf4",
    accent: "#dcfce7",
  },
  "purple-branch": {
    name: "Purple Branch",
    primary: "#7c3aed",
    secondary: "#f5f3ff",
    accent: "#ede9fe",
  },
};

export function getBrandPreset(key?: string): BrandPreset {
  if (!key) return BRAND_PRESETS.default;
  return BRAND_PRESETS[key] ?? BRAND_PRESETS.default;
}
