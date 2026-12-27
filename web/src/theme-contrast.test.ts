import { describe, expect, it } from "vitest";

import css from "./index.css?raw";

/** Each colour of the table in index.css, as [light, dark]. A colour without light-dark() is
 * the same in both. */
function palette(): Record<string, [string, string]> {
  const colours: Record<string, [string, string]> = {};
  for (const [, name, value] of css.matchAll(/--color-([\w-]+):\s*([^;]+);/g)) {
    const pair = value.match(/^light-dark\(\s*(#[0-9a-f]{6})\s*,\s*(#[0-9a-f]{6})\s*\)$/i);
    if (pair) colours[name] = [pair[1], pair[2]];
    else if (/^#[0-9a-f]{6}$/i.test(value.trim())) colours[name] = [value.trim(), value.trim()];
  }
  return colours;
}

/** WCAG 2's contrast ratio of two #rrggbb colours. */
function contrast(a: string, b: string): number {
  const luminance = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// The text pairs in use, and what each sits on: 4.5:1 (AA for normal text). Found by going
// through the components' classes (fills and hover fills with the text inside them); a colour
// a parent sets is not seen that way, so a new fill needs its pairs added here by hand.
const TEXT: [string, string][] = [
  ["ink", "paper"],
  ["ink", "surface"],
  ["ink", "sunken"],
  ["ink", "accent-soft"],
  ["ink", "hover"],
  ["ink", "doubt-soft"],
  ["muted", "doubt-soft"], // the voice's notes in its licence question (voices-card.tsx)
  ["ink", "danger-soft"],
  ["muted", "paper"],
  ["muted", "surface"],
  ["muted", "sunken"],
  ["muted", "accent-soft"],
  ["muted", "hover"],
  ["accent", "paper"],
  ["accent", "surface"],
  ["accent", "sunken"],
  ["accent", "accent-soft"],
  ["accent", "hover"],
  ["on-accent", "accent"],
  ["danger", "surface"],
  ["danger", "paper"],
  ["danger", "danger-soft"],
  // The sheet a conversation lies on, and the message box raised above it
  ["ink", "sheet"],
  ["muted", "sheet"],
  ["accent", "sheet"],
  ["danger", "sheet"],
  ["ink", "raised"],
  ["muted", "raised"],
  ["accent", "raised"],
];
// Edges and marks that must be seen, not read: 3:1 (WCAG 1.4.11). `line` is decorative and
// below it on purpose.
const NON_TEXT: [string, string][] = [
  ["accent", "surface"],
  ["accent", "paper"],
  ["field", "surface"],
  ["field", "paper"],
  ["doubt", "surface"],
  ["field", "sheet"],
  ["accent", "sheet"],
  ["accent", "raised"],
];

/** A light of the page (index.css :root) as [light, dark] rgba at its set strength: the
 * alpha is calc(a * var(--depth)) or calc(a * var(--open)). */
function light(name: string): [number[], number[]] {
  const strength = (knob: string) => Number(css.match(new RegExp(`--${knob}:\\s*([\\d.]+);`))?.[1]);
  const value = css.match(new RegExp(`--${name}:\\s*light-dark\\((.+)\\);`))?.[1] ?? "";
  const parts = [...value.matchAll(/rgb\((\d+) (\d+) (\d+) \/ calc\(([\d.]+) \* var\(--(\w+)\)\)\)/g)];
  const rgba = (m: RegExpMatchArray) => [Number(m[1]), Number(m[2]), Number(m[3]), Number(m[4]) * strength(m[5])];
  return [rgba(parts[0]), rgba(parts[1])];
}

/** `over` painted with `paint` (r, g, b, alpha) on top, as #rrggbb. */
function composite(over: string, paint: number[]): string {
  const [r, g, b, a] = paint;
  const base = [1, 3, 5].map((i) => parseInt(over.slice(i, i + 2), 16));
  const mixed = [r, g, b].map((c, i) => Math.round(c * a + base[i] * (1 - a)));
  return `#${mixed.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
}

describe("the colour table", () => {
  const colours = palette();

  it("has a light and a dark value for every pair checked", () => {
    for (const name of new Set([...TEXT, ...NON_TEXT].flat())) expect(colours[name], name).toBeDefined();
  });

  it.each(["light", "dark"] as const)("meets WCAG AA for the text pairs in use in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const failing = TEXT.map(([fg, bg]) => [fg, bg, contrast(colours[fg][i], colours[bg][i])] as const)
      .filter(([, , ratio]) => ratio < 4.5)
      .map(([fg, bg, ratio]) => `${fg} on ${bg}: ${ratio.toFixed(2)}`);
    expect(failing).toEqual([]);
  });

  // .btn-primary under the pointer: brightness-110 over the accent. Browsers brighten in sRGB;
  // in linear light it would come out brighter still, so both are checked.
  it.each(["light", "dark"] as const)("keeps a main button's label readable under the pointer in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    expect(css).toMatch(/\.btn-primary \{[^}]*hover:brightness-110/);
    const brighter = (hex: string, linear: boolean) => {
      const channels = [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16) / 255);
      const out = channels.map((c) => {
        if (!linear) return Math.min(1, c * 1.1);
        const lin = c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        const up = Math.min(1, lin * 1.1);
        return up <= 0.0031308 ? up * 12.92 : 1.055 * up ** (1 / 2.4) - 0.055;
      });
      return `#${out.map((c) => Math.round(c * 255).toString(16).padStart(2, "0")).join("")}`;
    };
    for (const linear of [false, true]) {
      const ratio = contrast(colours["on-accent"][i], brighter(colours.accent[i], linear));
      expect(ratio, `${linear ? "linear" : "sRGB"}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(["light", "dark"] as const)("keeps edges and marks at 3:1 in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const failing = NON_TEXT.map(([fg, bg]) => [fg, bg, contrast(colours[fg][i], colours[bg][i])] as const)
      .filter(([, , ratio]) => ratio < 3)
      .map(([fg, bg, ratio]) => `${fg} on ${bg}: ${ratio.toFixed(2)}`);
    expect(failing).toEqual([]);
  });

  // The light behind every page, each at full strength where it is brightest, over the page:
  // text that stands straight on the page still meets AA there. (The three peak in different
  // corners and fade out; the painted page was also measured, docs/acceptance/ui-look.md.)
  it.each(["light", "dark"] as const)("keeps text and edges readable on the calm light in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const failing: string[] = [];
    for (const name of ["light-top", "light-side", "light-foot"]) {
      const ground = composite(colours.paper[i], light(name)[i]);
      for (const [fg, needed] of [["ink", 4.5], ["muted", 4.5], ["accent", 4.5], ["danger", 4.5], ["field", 3]] as const) {
        const ratio = contrast(colours[fg][i], ground);
        if (ratio < needed) failing.push(`${fg} on ${name}: ${ratio.toFixed(2)}`);
      }
    }
    expect(failing).toEqual([]);
  });

  // The strong light of an empty chat and of Projects with 0 to 4 projects. What stands straight
  // on it, measured in Chromium from 320×256 to 1280×800 (docs/acceptance/ui-look.md): page
  // titles, the empty page's line (all ink), and the book (accent; decorative, aria-hidden, held
  // to 3:1 all the same). Muted text and links there lie on cards: the project list, the account
  // bar, the message box. A new text on these pages needs a card, or a line here.
  it.each(["light", "dark"] as const)("keeps the empty page's line and mark readable on its light in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const top = css.match(/--open-top:\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\)/i)!.slice(1, 3);
    const failing: string[] = [];
    for (const name of ["open-main", "open-side", "open-base"]) {
      const ground = composite(top[i], light(name)[i]);
      for (const [fg, needed] of [["ink", 4.5], ["accent", 3]] as const) {
        const ratio = contrast(colours[fg][i], ground);
        if (ratio < needed) failing.push(`${fg} on ${name}: ${ratio.toFixed(2)}`);
      }
    }
    expect(failing).toEqual([]);
  });

  // The three parts of the strong light peak in different places; ink must hold even where all
  // three would lie on top of each other at full strength, brighter than any real point.
  it.each(["light", "dark"] as const)("keeps ink readable where all of the strong light meets in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const top = css.match(/--open-top:\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\)/i)!.slice(1, 3);
    const ground = ["open-main", "open-side", "open-base"].reduce((g, n) => composite(g, light(n)[i]), top[i]);
    const ratio = contrast(colours.ink[i], ground);
    expect(ratio, ratio.toFixed(2)).toBeGreaterThanOrEqual(4.5);
  });

  it("reads the lights at the strength set in index.css", () => {
    expect(light("light-top")[0]).toEqual([70, 170, 138, 0.155 * 1.2]);
    expect(light("open-main")[1]).toEqual([34, 156, 118, 0.6]);
  });

  it("measures as WCAG does", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#777777", "#ffffff")).toBeCloseTo(4.48, 2);
  });
});

describe("the depth, where it must give way", () => {
  /** The rules inside `@media <query> { … }` in index.css, braces balanced. */
  function block(query: string): string {
    const start = css.indexOf(`@media ${query}`);
    expect(start, query).toBeGreaterThan(-1);
    let depth = 0;
    for (let i = css.indexOf("{", start); i < css.length; i++) {
      if (css[i] === "{") depth++;
      if (css[i] === "}" && --depth === 0) return css.slice(start, i + 1);
    }
    return "";
  }

  it("turns light, shadow and glow off when more contrast is asked for", () => {
    const rules = block("(prefers-contrast: more)");
    expect(rules).toMatch(/--depth:\s*0;/);
    expect(rules).toMatch(/\.open-light\s*\{\s*display:\s*none;/);
    expect(rules).toMatch(/--color-line:\s*var\(--color-field\);/);
  });

  it("hides both lights in the system's own colours, and when printed", () => {
    expect(block("(forced-colors: active)")).toMatch(/body::before,\s*\.open-light\s*\{\s*display:\s*none;/);
    const print = block("print");
    expect(print).toMatch(/--depth:\s*0;/);
    expect(print).toMatch(/\.open-light\s*\{\s*display:\s*none;/);
  });

  it("fades the empty page's light only for those who don't ask for less motion", () => {
    expect(block("(prefers-reduced-motion: no-preference)")).toMatch(/\.open-light\s*\{\s*transition:\s*opacity/);
  });
});
