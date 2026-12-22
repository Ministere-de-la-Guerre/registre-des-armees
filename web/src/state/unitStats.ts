// Which unit stats the app shows: the standard ones, or the dataset's alternative variant
// (CorpsIndex.unitStatsVariant; only accuracy and reload skill differ, so builds and prices
// are the same either way). A per-device preference in localStorage, like the palette.
import { useSyncExternalStore } from "react";
import type { CorpsIndex, FactionRoster } from "../domain/types";

export type UnitStatsChoice = "standard" | "variant";

const KEY = "registre.unitStats";
const listeners = new Set<() => void>();
// Holds the choice only when storage refused it, so it still works for this session.
let unsaved: UnitStatsChoice | null = null;

export function loadUnitStats(): UnitStatsChoice {
  if (unsaved) return unsaved;
  try {
    return localStorage.getItem(KEY) === "variant" ? "variant" : "standard";
  } catch {
    return "standard";
  }
}

export function saveUnitStats(choice: UnitStatsChoice): void {
  try {
    localStorage.setItem(KEY, choice);
    unsaved = null;
  } catch {
    unsaved = choice;
  }
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void): () => void {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

/** The stored choice, live. */
export function useUnitStatsChoice(): UnitStatsChoice {
  return useSyncExternalStore(subscribe, loadUnitStats);
}

/** The choice in effect: always "standard" for a dataset without a variant, whatever is stored. */
export function useActiveUnitStats(index: CorpsIndex | null): UnitStatsChoice {
  const choice = useUnitStatsChoice();
  return index?.unitStatsVariant ? choice : "standard";
}

// Cached so a roster keeps one variant copy: the planner and builder key work on roster identity.
const variants = new WeakMap<FactionRoster, FactionRoster>();

/** The roster as it should be shown under `choice`. "standard" returns the roster itself. */
export function applyUnitStats(roster: FactionRoster, choice: UnitStatsChoice): FactionRoster {
  if (choice === "standard") return roster;
  let variant = variants.get(roster);
  if (!variant) {
    variant = {
      ...roster,
      cards: roster.cards.map((c) => (c.variantStats ? { ...c, stats: { ...c.stats, ...c.variantStats } } : c)),
    };
    variants.set(roster, variant);
  }
  return variant;
}
