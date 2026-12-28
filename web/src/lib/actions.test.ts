import { afterEach, describe, expect, it, vi } from "vitest";
import { actionColors, DEFAULT_PALETTE, loadPalette } from "./actions";

const saved = (text: string | null) => vi.stubGlobal("localStorage", { getItem: () => text });
afterEach(() => vi.unstubAllGlobals());

const luminance = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
};

describe("action colors", () => {
  it("keeps the default hand labels readable", () => {
    const label = luminance("#f7f8f8");
    for (const color of Object.values(DEFAULT_PALETTE))
      expect((label + 0.05) / (luminance(color) + 0.05)).toBeGreaterThanOrEqual(4.5);
  });

  it("falls back per color when the saved palette is unusable", () => {
    for (const text of [null, "not json", "[]", '"red"']) {
      saved(text);
      expect(loadPalette()).toEqual(DEFAULT_PALETTE);
    }
    saved('{"fold":"#112233","passive":"green","small":5}');
    expect(loadPalette()).toEqual({ ...DEFAULT_PALETTE, fold: "#112233" });
  });

  it("darkens bets with their size and reaches the largest shade from four sizes on", () => {
    const share = (color: string) => Number(/large\) ([\d.]+)%/.exec(color)![1]);
    const bets = (n: number) => actionColors(["check", ...Array.from({ length: n }, (_, i) => `bet ${i + 1}`)]).slice(1).map(share);
    expect(bets(1)).toEqual([0]);
    expect(bets(4)).toEqual([0, 33.3, 66.7, 100]);
    expect(bets(6).at(-1)).toBe(100);
  });
});
