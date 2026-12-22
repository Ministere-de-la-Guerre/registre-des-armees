// @vitest-environment jsdom
// Switching unit stats: the open builder keeps its build, filters and undo, and the
// choice is offered only for a dataset that has a variant.

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import App from "../App";
import { loadCorpsIndex, loadFaction } from "../data/load";
import type { CorpsIndex } from "../domain/types";
import { optimiseBuild } from "../state/optimiser";
import { buildToSaved } from "../state/saves";
import { saveUnitStats } from "../state/unitStats";
import { makeRoster, makeUnit } from "../test/factories";
import { Builder } from "./Builder";
import { SettingsPanel } from "./SettingsPanel";
import { usePlanRosters } from "./usePlanRosters";

vi.mock("../data/load", () => ({ loadCorpsIndex: vi.fn(), loadFaction: vi.fn() }));
vi.mock("../pwa", () => ({ applyUpdate: vi.fn(), isWebTarget: () => false, registerPwa: vi.fn() }));
vi.mock("../state/optimiser", async (actual) => ({
  ...(await actual<typeof import("../state/optimiser")>()),
  optimiseBuild: vi.fn(),
}));

const roster = {
  ...makeRoster([
    makeUnit({ unitKey: "line", name: "Line Regiment", cap: 5, groupCap: 5, variantStats: { accuracy: 35, reloadSkill: 55 } }),
    makeUnit({ unitKey: "guard", name: "Guard Regiment", cap: 5, groupCap: 5 }),
  ]),
  optimiser: {} as never,
};
const VARIANT = { id: "musket-bug-beta.1", label: "Musket Bug beta.1" };

beforeAll(() => {
  class NoopObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", NoopObserver);
  vi.stubGlobal("IntersectionObserver", NoopObserver);
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    onchange: null,
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  Element.prototype.scrollIntoView = () => {};
});

afterEach(() => {
  cleanup();
  saveUnitStats("standard");
  localStorage.clear();
});

const gridCard = (key: string) => document.querySelector<HTMLElement>(`.map [data-unit-key="${key}"]`)!;

/** Accuracy as the details panel shows it for the line regiment. */
function shownAccuracy(): string {
  fireEvent.contextMenu(gridCard("line"));
  const row = within(screen.getByRole("dialog", { name: "Line Regiment" })).getByText("Accuracy").parentElement!;
  const text = row.textContent!;
  fireEvent.keyDown(document, { key: "Escape" });
  return text.replace("Accuracy", "");
}

const summary = { cards: 1, cost: 500, rebate: 0, listCost: 500, value: 500, efficiency: 1, groupsCompleted: 0, staffName: null };
const optimised = { instances: [{ id: "o", unitKey: "guard" }], staffSlotUnitKey: null };
const outcome = { ok: true, build: optimised, summary, status: "Optimal" } as never;

describe("switching unit stats in an open builder", () => {
  const seed = buildToSaved(
    {
      build: { instances: [{ id: "x", unitKey: "line" }], staffSlotUnitKey: null },
      config: { density: "comfortable", showCombatGenerals: true },
      factionKey: roster.factionKey,
      armyCorpsName: roster.armyCorpsName,
    },
    { name: "Seeded" },
  );

  it("shows the new stats and keeps the build and filters, without reporting an edit", () => {
    const onBuildChange = vi.fn();
    const ui = (unitStats: "standard" | "variant") => (
      <Builder roster={roster} unitStats={unitStats} postFlag={null} onBack={() => {}} initialSaved={seed} onBuildChange={onBuildChange} />
    );
    const { rerender } = render(ui("standard"));
    fireEvent.click(gridCard("guard"));
    const chip = screen.getByRole("button", { name: "Combat generals" });
    fireEvent.click(chip);
    expect(shownAccuracy()).toBe("50");

    rerender(ui("variant"));
    expect(shownAccuracy()).toBe("35");
    expect(chip.className).not.toContain(" on");
    fireEvent.click(gridCard("guard"));
    const reported = onBuildChange.mock.calls.at(-1)![0];
    // The seeded unit, the earlier add and the one just made: nothing was reseeded.
    expect(reported.build.instances.map((i: { unitKey: string }) => i.unitKey)).toEqual(["line", "guard", "guard"]);
    expect(onBuildChange).toHaveBeenCalledTimes(2);

    rerender(ui("standard"));
    expect(shownAccuracy()).toBe("50");
    expect(onBuildChange).toHaveBeenCalledTimes(2);
  });

  it("applies an optimiser run that was in progress, and keeps its undo", async () => {
    let finish!: () => void;
    vi.mocked(optimiseBuild).mockReturnValue(new Promise((resolve) => (finish = () => resolve(outcome))));
    const onBuildChange = vi.fn();
    const ui = (unitStats: "standard" | "variant") => (
      <Builder roster={roster} unitStats={unitStats} postFlag={null} onBack={() => {}} onBuildChange={onBuildChange} />
    );
    const { rerender } = render(ui("standard"));
    fireEvent.click(screen.getByRole("button", { name: "Optimise…" }));
    const dialog = screen.getByRole("dialog", { name: "Optimise build" });
    expect(within(dialog).queryByText(/standard 9\.6\.1 stats/)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Optimise" }));

    rerender(ui("variant"));
    expect(within(dialog).getByText(/standard 9\.6\.1 stats/)).toBeTruthy();
    await act(async () => finish());
    expect(onBuildChange.mock.calls.at(-1)![0].build).toBe(optimised);

    rerender(ui("standard"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo optimise" }));
    expect(onBuildChange.mock.calls.at(-1)![0].build.instances).toEqual([]);
  });
});

describe("usePlanRosters", () => {
  it("shows loaded rosters under the choice without fetching again", async () => {
    vi.mocked(loadFaction).mockReset().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(roster);
    let api!: ReturnType<typeof usePlanRosters>;
    function Probe({ unitStats }: { unitStats: "standard" | "variant" }) {
      api = usePlanRosters(["f"], true, unitStats);
      return null;
    }
    const accuracy = () => {
      const load = api.loads.get("f");
      return load?.status === "ready" ? load.roster.cards[0].stats.accuracy : load?.status;
    };
    const { rerender } = render(<Probe unitStats="standard" />);
    await waitFor(() => expect(accuracy()).toBe("error"));
    rerender(<Probe unitStats="variant" />);
    expect(accuracy()).toBe("error");

    await act(async () => api.retry("f"));
    expect(accuracy()).toBe(35);
    rerender(<Probe unitStats="standard" />);
    expect(accuracy()).toBe(50);
    expect(await api.ensure("f")).toBe(roster);
    expect(loadFaction).toHaveBeenCalledTimes(2);
  });
});

describe("unit stats setting", () => {
  it("is absent without a variant", () => {
    render(<SettingsPanel onClose={() => {}} />);
    expect(screen.queryByText("Unit stats")).toBeNull();
  });

  it("offers both choices and remembers the pick", () => {
    render(<SettingsPanel unitStatsVariant={VARIANT} onClose={() => {}} />);
    const variant = screen.getByRole<HTMLInputElement>("radio", { name: "NTW3 9.6.1 + Musket Bug beta.1" });
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "NTW3 9.6.1" }).checked).toBe(true);
    fireEvent.click(variant);
    expect(variant.checked).toBe(true);
    expect(localStorage.getItem("registre.unitStats")).toBe("variant");
  });

  const index = (unitStatsVariant: CorpsIndex["unitStatsVariant"]): CorpsIndex => ({ schemaVersion: 5, sides: [], unitStatsVariant });

  it("badges the app while on, and the badge opens Settings", async () => {
    vi.mocked(loadCorpsIndex).mockResolvedValue(index(VARIANT));
    saveUnitStats("variant");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: VARIANT.label }));
    expect(screen.getByText("Unit stats")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "NTW3 9.6.1" }));
    expect(screen.queryByRole("button", { name: VARIANT.label })).toBeNull();
  });

  it("ignores a stored choice when the dataset has no variant", async () => {
    vi.mocked(loadCorpsIndex).mockResolvedValue(index(null));
    saveUnitStats("variant");
    render(<App />);
    await waitFor(() => expect(screen.queryByText("Loading corps…")).toBeNull());
    expect(document.querySelector(".unit-stats-badge")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "⚙ Settings" }));
    expect(screen.queryByText("Unit stats")).toBeNull();
  });
});
