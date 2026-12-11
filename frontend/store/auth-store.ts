/**
 * auth-store.ts  —  vanilla Zustand store (SSR-safe)
 *
 * Deliberately does NOT import from "zustand/react" so this module is safe to
 * import in any context, including the SSR bundle.  React components that need
 * reactive access to the store should call useStore() from "zustand/react"
 * themselves — see auth-context.tsx / sso-callback/page.tsx for examples.
 *
 * Non-React callers (api-client.ts) use authStore.getState() directly.
 */
import { createStore } from "zustand/vanilla";

export interface AuthState {
  /** JWT access token held in memory only — never written to localStorage or cookies. */
  accessToken: string | null;
  setAccessToken: (token: string | null) => void;
}

export const authStore = createStore<AuthState>()((set) => ({
  accessToken: null,
  setAccessToken: (token) => set({ accessToken: token }),
}));
