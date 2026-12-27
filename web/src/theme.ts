import { useSyncExternalStore } from "react";

/** The key public/theme.js reads before the first paint: change both together. */
export const THEME_KEY = "lectern.theme";
export const THEMES = ["system", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

function stored(): Theme {
  try {
    const value = window.localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system"; // storage refused (a private window, blocked site data)
  }
}

/** The page's colours follow `data-theme` on the root element; without it, the device. */
function apply(theme: Theme): void {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}
/** A choice that could not be kept (storage refused) still holds in this page until a reload. */
let unkept: Theme | null = null;

/** Who shows the choice in this page (the Appearance card), told when it changes. */
const watchers = new Set<() => void>();
function told(): void {
  watchers.forEach((watcher) => watcher());
}
function watch(watcher: () => void): () => void {
  watchers.add(watcher);
  return () => watchers.delete(watcher);
}

/** A choice made in another tab reaches this one, whatever page it shows: called once, for the
 * whole app, in main.tsx. Returns what stops it (for tests). */
export function themeFollowsOtherTabs(): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== THEME_KEY && event.key !== null) return; // null: storage cleared
    unkept = null;
    apply(stored());
    told();
  };
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}

/** Light, dark, or as the device is set: this browser's choice, kept in its storage as Read
 * replies aloud is, so it works on the sign-in page too. public/theme.js applies it before the
 * first paint; themeFollowsOtherTabs keeps the page in step with other tabs. */
export function useTheme(): [Theme, (theme: Theme) => void] {
  const theme = useSyncExternalStore(watch, () => unkept ?? stored());
  function change(next: Theme) {
    apply(next);
    try {
      if (next === "system") window.localStorage.removeItem(THEME_KEY);
      else window.localStorage.setItem(THEME_KEY, next);
      unkept = null;
    } catch {
      unkept = next; // not kept: it holds until the page is reloaded
    }
    told();
  }
  return [theme, change];
}
