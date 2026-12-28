/** The colors of a strategy: bets and raises run from `small` to `large` by size. */
export interface ActionPalette {
  fold: string;
  passive: string;
  small: string;
  large: string;
}

/** Each default reaches a contrast ratio of 4.5 with the white hand labels. */
export const DEFAULT_PALETTE: ActionPalette = {
  fold: "#3772bb",
  passive: "#247e56",
  small: "#ce3727",
  large: "#8b40b2",
};

const KEYS = Object.keys(DEFAULT_PALETTE) as (keyof ActionPalette)[];
const STORAGE_KEY = "solvers.actionColors";

/** The palette saved in this browser; a missing or unreadable color is the default. */
export function loadPalette(): ActionPalette {
  let saved: Partial<Record<keyof ActionPalette, unknown>> | null = null;
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
  } catch {
    // Not JSON: use the defaults.
  }
  const palette = { ...DEFAULT_PALETTE };
  for (const key of KEYS) {
    const color = saved?.[key];
    if (typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color)) palette[key] = color;
  }
  return palette;
}

/** Shows the palette on the whole page. The colors are CSS variables, so nothing renders again. */
export function applyPalette(palette: ActionPalette): void {
  for (const key of KEYS) document.documentElement.style.setProperty(`--action-${key}`, palette[key]);
}

export function savePalette(palette: ActionPalette): void {
  applyPalette(palette);
  localStorage.setItem(STORAGE_KEY, JSON.stringify(palette));
}

/** Forgets the saved palette, so this browser follows the default again. */
export function resetPalette(): ActionPalette {
  localStorage.removeItem(STORAGE_KEY);
  applyPalette(DEFAULT_PALETTE);
  return DEFAULT_PALETTE;
}

/**
 * CSS colors for one node's action labels. Bets and raises take their shade
 * by their order in the menu, which runs from small to large: the first is
 * `small`, the last of several is `large`, and the others lie evenly between.
 */
export function actionColors(labels: string[]): string[] {
  const count = labels.filter((label) => label !== "fold" && label !== "check" && label !== "call").length;
  let rank = 0;
  return labels.map((label) => {
    if (label === "fold") return "var(--action-fold)";
    if (label === "check" || label === "call") return "var(--action-passive)";
    const large = Math.round((rank++ * 1000) / Math.max(1, count - 1)) / 10;
    return `color-mix(in oklab, var(--action-large) ${large}%, var(--action-small))`;
  });
}
