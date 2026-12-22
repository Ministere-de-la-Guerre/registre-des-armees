import { afterEach, describe, expect, it, vi } from "vitest";
import { loadCorpsIndex, normalizeCard } from "./load";

const card = { unitKey: "u", factionKey: "f", cost: 1, cap: 1 };

afterEach(() => vi.unstubAllGlobals());

const indexFrom = (raw: object) => {
  vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => raw }));
  return loadCorpsIndex();
};

describe("unit stats variant normalisation", () => {
  it("keeps a full accuracy/reload pair and drops anything else", () => {
    expect(normalizeCard({ ...card, variantStats: { accuracy: 35, reloadSkill: 55, morale: 1 } })?.variantStats).toEqual({
      accuracy: 35,
      reloadSkill: 55,
    });
    for (const bad of [undefined, null, 5, {}, { accuracy: 35 }, { accuracy: "35", reloadSkill: 55 }]) {
      expect(normalizeCard({ ...card, variantStats: bad })?.variantStats).toBeNull();
    }
  });

  it("reads the index's variant only when it has an id and a label", async () => {
    expect((await indexFrom({ unitStatsVariant: { id: "v", label: "Variant" } })).unitStatsVariant).toEqual({
      id: "v",
      label: "Variant",
    });
    for (const bad of [undefined, "v", { id: "v" }, { id: "v", label: "" }]) {
      expect((await indexFrom({ unitStatsVariant: bad })).unitStatsVariant).toBeNull();
    }
  });
});
