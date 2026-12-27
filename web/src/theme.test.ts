import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, onTestFinished } from "vitest";

import indexHtml from "../index.html?raw";
import themeScript from "../public/theme.js?raw";
import mainSource from "./main.tsx?raw";
import { THEME_KEY, themeFollowsOtherTabs, useTheme } from "./theme";

const shown = () => document.documentElement.dataset.theme;

afterEach(() => {
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe("useTheme", () => {
  it("follows the device until one is chosen, and again after System", () => {
    const { result } = renderHook(() => useTheme());
    expect(result.current[0]).toBe("system");
    expect(shown()).toBeUndefined();

    act(() => result.current[1]("dark"));
    expect([result.current[0], shown(), window.localStorage.getItem(THEME_KEY)]).toEqual(["dark", "dark", "dark"]);

    act(() => result.current[1]("system"));
    expect([shown(), window.localStorage.getItem(THEME_KEY)]).toEqual([undefined, null]);
  });

  it("starts from the choice kept in this browser", () => {
    window.localStorage.setItem(THEME_KEY, "light");
    expect(renderHook(() => useTheme()).result.current[0]).toBe("light");
  });

  it("ignores a kept value it doesn't know", () => {
    window.localStorage.setItem(THEME_KEY, "sepia");
    expect(renderHook(() => useTheme()).result.current[0]).toBe("system");
  });

  it("takes a change made in another tab, and leaves other keys alone", () => {
    const stop = themeFollowsOtherTabs();
    const { result } = renderHook(() => useTheme());
    onTestFinished(stop);
    window.localStorage.setItem(THEME_KEY, "light");
    act(() => void window.dispatchEvent(new StorageEvent("storage", { key: "lectern.voice.autoread" })));
    expect(result.current[0]).toBe("system");

    act(() => void window.dispatchEvent(new StorageEvent("storage", { key: THEME_KEY })));
    expect([result.current[0], shown()]).toEqual(["light", "light"]);
  });

  it("still changes the page when the browser refuses to keep it", () => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = () => {
      throw new DOMException("refused", "QuotaExceededError");
    };
    try {
      const { result } = renderHook(() => useTheme());
      act(() => result.current[1]("dark"));
      expect([result.current[0], shown()]).toEqual(["dark", "dark"]);
    } finally {
      Storage.prototype.setItem = setItem;
    }
  });
});

describe("a change made in another tab", () => {
  const fromOtherTab = (key: string | null) =>
    act(() => void window.dispatchEvent(new StorageEvent("storage", { key })));

  // Every page, not only Models & memory: Projects, a chat, sign-in and first run have no
  // Appearance card, so nothing there calls useTheme.
  it("reaches a page without the Appearance card: dark, back to System, and storage cleared", () => {
    const stop = themeFollowsOtherTabs();
    onTestFinished(stop);

    window.localStorage.setItem(THEME_KEY, "dark");
    fromOtherTab(THEME_KEY);
    expect(shown()).toBe("dark");

    window.localStorage.removeItem(THEME_KEY); // System chosen there
    fromOtherTab(THEME_KEY);
    expect(shown()).toBeUndefined();

    window.localStorage.setItem(THEME_KEY, "light");
    fromOtherTab(THEME_KEY);
    window.localStorage.clear(); // the site's data cleared: the event has no key
    fromOtherTab(null);
    expect(shown()).toBeUndefined();
  });

  it("is listened for once, for the whole app, before it renders", () => {
    const call = mainSource.indexOf("themeFollowsOtherTabs()");
    expect(call).toBeGreaterThan(-1);
    expect(call).toBeLessThan(mainSource.indexOf("createRoot("));
  });
});

describe("public/theme.js, before the first paint", () => {
  // The file the page loads, run as the browser runs it
  const run = new Function(themeScript) as () => void;

  it("sets the kept theme under the key useTheme keeps it in", () => {
    window.localStorage.setItem(THEME_KEY, "dark");
    run();
    expect(shown()).toBe("dark");
  });

  it("sets nothing for System or a value it doesn't know", () => {
    run();
    expect(shown()).toBeUndefined();
    window.localStorage.setItem(THEME_KEY, "sepia");
    run();
    expect(shown()).toBeUndefined();
  });

  it("is loaded in <head> as a plain, blocking script, before the app and its styles", () => {
    const head = indexHtml.slice(0, indexHtml.indexOf("</head>"));
    expect(head).toMatch(/<script src="\/theme\.js"><\/script>/);
    expect(indexHtml.indexOf("/theme.js")).toBeLessThan(indexHtml.indexOf("/src/main.tsx"));
    expect(head).toContain('<meta name="color-scheme" content="light dark" />');
  });
});
