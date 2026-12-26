import "./i18n";

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AppearanceCard } from "./appearance-card";
import { THEME_KEY } from "./theme";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe("AppearanceCard", () => {
  it("offers System, Light and Dark as one named group, System chosen at first", () => {
    render(<AppearanceCard />);
    expect(screen.getByRole("heading", { name: "Appearance" })).toBeTruthy();
    expect(screen.getByRole("group", { name: "Theme" })).toBeTruthy();
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    expect(radios.map((r) => [r.labels?.[0].textContent, r.checked])).toEqual([
      ["System", true],
      ["Light", false],
      ["Dark", false],
    ]);
    expect(screen.getByText(/kept in this browser/)).toBeTruthy();
  });

  it("changes the page and keeps the choice when one is picked", () => {
    render(<AppearanceCard />);
    fireEvent.click(screen.getByLabelText("Dark"));
    expect((screen.getByLabelText("Dark") as HTMLInputElement).checked).toBe(true);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("dark");

    fireEvent.click(screen.getByLabelText("System"));
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(window.localStorage.getItem(THEME_KEY)).toBeNull();
  });

  it("shows the choice already kept in this browser", () => {
    window.localStorage.setItem(THEME_KEY, "light");
    render(<AppearanceCard />);
    expect((screen.getByLabelText("Light") as HTMLInputElement).checked).toBe(true);
  });

  it("is native radio buttons, so the keyboard reaches them and arrows move the choice", () => {
    render(<AppearanceCard />);
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    // One group (one name), not hidden from the keyboard: the browser moves the choice with
    // the arrow keys. sr-only hides the dot from the eye only.
    expect(new Set(radios.map((r) => r.name))).toEqual(new Set(["theme"]));
    expect(radios.every((r) => r.tabIndex !== -1 && !r.disabled)).toBe(true);
  });
});
