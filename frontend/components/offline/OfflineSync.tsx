"use client";

/**
 * Runs on every dashboard page while signed in: registers the service worker
 * (so the offline pages can open with no connection), follows the
 * organisation's offline switch, and sends what is waiting on this device:
 * on opening, when the connection comes back, and every minute while
 * something waits.
 */

import { useEffect, useRef } from "react";
import { useAuth } from "@/context/auth-context";
import { toast } from "@/lib/toast";
import { updateProfile, wipeDownloads } from "@/lib/offline/device";
import { getOfflineSettings, reportText, syncOutbox } from "@/lib/offline/sync";
import { useOfflineState } from "@/lib/offline/use-offline";

const SYNC_EVERY_MS = 60_000;

export function registerServiceWorker(): void {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  const dev = process.env.NODE_ENV === "development";
  navigator.serviceWorker.register(dev ? "/sw.js?dev=1" : "/sw.js", { scope: "/" }).catch(() => {
    /* Not available here (private window, old browser): offline pages then
       work only while a tab stays open. */
  });
}

export function OfflineSync() {
  const { state } = useAuth();
  const offline = useOfflineState();
  const userId = state.status === "authenticated" ? state.user.id : null;
  const checkedSettings = useRef(false);

  useEffect(() => {
    registerServiceWorker();
  }, []);

  const mine = !!(userId && offline.profile && offline.profile.userId === userId);

  // The organisation's switch and its day limit (Settings → Technical).
  useEffect(() => {
    if (!mine || checkedSettings.current || !offline.online) return;
    checkedSettings.current = true;
    getOfflineSettings()
      .then(async (settings) => {
        if (!settings.offline_allowed) await wipeDownloads();
        else await updateProfile({ maxDays: settings.offline_max_days });
      })
      .catch(() => {
        checkedSettings.current = false;
      });
  }, [mine, offline.online]);

  const canSend = mine && offline.unlocked && offline.online && offline.waiting > 0;

  useEffect(() => {
    if (!canSend || !userId) return;
    let stopped = false;
    const send = async () => {
      const report = await syncOutbox(userId).catch(() => null);
      if (stopped || !report) return;
      const text = reportText(report);
      if (text && (report.sent || report.needAttention)) toast(text);
    };
    void send();
    const timer = setInterval(send, SYNC_EVERY_MS);
    window.addEventListener("online", send);
    return () => {
      stopped = true;
      clearInterval(timer);
      window.removeEventListener("online", send);
    };
  }, [canSend, userId]);

  return null;
}
