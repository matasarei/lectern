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

// Text, and what it sits on: 4.5:1 (AA for normal text).
const TEXT: [string, string][] = [
  ["ink", "paper"],
  ["ink", "surface"],
  ["ink", "sunken"],
  ["ink", "accent-soft"],
  ["ink", "hover"],
  ["ink", "doubt-soft"],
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
];
// Edges and marks that must be seen, not read: 3:1 (WCAG 1.4.11). `line` is decorative and
// below it on purpose.
const NON_TEXT: [string, string][] = [
  ["accent", "surface"],
  ["accent", "paper"],
  ["field", "surface"],
  ["field", "paper"],
  ["doubt", "surface"],
];

describe("the colour table", () => {
  const colours = palette();

  it("has a light and a dark value for every pair checked", () => {
    for (const name of new Set([...TEXT, ...NON_TEXT].flat())) expect(colours[name], name).toBeDefined();
  });

  it.each(["light", "dark"] as const)("meets WCAG AA for every text pair in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const failing = TEXT.map(([fg, bg]) => [fg, bg, contrast(colours[fg][i], colours[bg][i])] as const)
      .filter(([, , ratio]) => ratio < 4.5)
      .map(([fg, bg, ratio]) => `${fg} on ${bg}: ${ratio.toFixed(2)}`);
    expect(failing).toEqual([]);
  });

  it.each(["light", "dark"] as const)("keeps edges and marks at 3:1 in %s", (theme) => {
    const i = theme === "light" ? 0 : 1;
    const failing = NON_TEXT.map(([fg, bg]) => [fg, bg, contrast(colours[fg][i], colours[bg][i])] as const)
      .filter(([, , ratio]) => ratio < 3)
      .map(([fg, bg, ratio]) => `${fg} on ${bg}: ${ratio.toFixed(2)}`);
    expect(failing).toEqual([]);
  });

  it("measures as WCAG does", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#777777", "#ffffff")).toBeCloseTo(4.48, 2);
  });
});
