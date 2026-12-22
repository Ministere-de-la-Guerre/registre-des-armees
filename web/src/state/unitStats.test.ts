// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeRoster, makeUnit } from "../test/factories";
import { applyUnitStats, loadUnitStats, saveUnitStats } from "./unitStats";

afterEach(() => {
  vi.restoreAllMocks();
  saveUnitStats("standard");
  localStorage.clear();
});

describe("applyUnitStats", () => {
  const changed = makeUnit({ unitKey: "changed", variantStats: { accuracy: 35, reloadSkill: 55 } });
  const same = makeUnit({ unitKey: "same" });
  const roster = makeRoster([changed, same]);

  it("returns the roster itself for standard", () => {
    expect(applyUnitStats(roster, "standard")).toBe(roster);
  });

  it("replaces only accuracy and reload, leaving the input and unchanged cards alone", () => {
    const shown = applyUnitStats(roster, "variant");
    expect(shown.cards[0].stats).toEqual({ ...changed.stats, accuracy: 35, reloadSkill: 55 });
    expect(shown.cards[0].cost).toBe(changed.cost);
    expect(shown.cards[1]).toBe(same);
    expect(changed.stats).toMatchObject({ accuracy: 50, reloadSkill: 40 });
    // One copy per roster, so views keyed on identity are not rebuilt on every read.
    expect(applyUnitStats(roster, "variant")).toBe(shown);
  });
});

describe("unit stats choice", () => {
  it("defaults to standard, also for an unknown stored value", () => {
    expect(loadUnitStats()).toBe("standard");
    localStorage.setItem("registre.unitStats", "other");
    expect(loadUnitStats()).toBe("standard");
  });

  it("is stored under registre.unitStats", () => {
    saveUnitStats("variant");
    expect(localStorage.getItem("registre.unitStats")).toBe("variant");
    expect(loadUnitStats()).toBe("variant");
  });

  it("still works for the session when storage fails", () => {
    const blocked = () => {
      throw new Error("blocked");
    };
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    expect(loadUnitStats()).toBe("standard");
    saveUnitStats("variant");
    expect(loadUnitStats()).toBe("variant");
  });
});
