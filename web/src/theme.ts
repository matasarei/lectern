import { useEffect, useState } from "react";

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

/** Light, dark, or as the device is set: this browser's choice, kept in its storage as Read
 * replies aloud is, so it works on the sign-in page too. A change made in another tab reaches
 * this one. public/theme.js applies it before the first paint. */
export function useTheme(): [Theme, (theme: Theme) => void] {
  const [theme, setTheme] = useState(stored);
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_KEY && event.key !== null) return; // null: storage cleared
      const now = stored();
      apply(now);
      setTheme(now);
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);
  function change(next: Theme) {
    setTheme(next);
    apply(next);
    try {
      if (next === "system") window.localStorage.removeItem(THEME_KEY);
      else window.localStorage.setItem(THEME_KEY, next);
    } catch {
      // not kept: it holds until the page is reloaded
    }
  }
  return [theme, change];
}
