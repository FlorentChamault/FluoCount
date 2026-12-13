import type { Cell, PairDetail, Params, State } from "./types";

/** Même règle que le serveur, recalculée ici pour que le curseur de seuil réponde en direct. */
export function thresholdOf(pair: Pick<PairDetail, "background" | "otsu_threshold">, params: Params): number | null {
  if (params.method === "absolu") return params.value;
  if (params.method === "otsu") return pair.otsu_threshold;
  return pair.background && pair.background > 0 ? pair.background * params.k : null;
}

export const autoState = (cell: Cell, threshold: number | null): "pos" | "neg" | null =>
  threshold === null ? null : cell.core_fluo > threshold ? "pos" : "neg";

export const stateOf = (cell: Cell, threshold: number | null): State | null =>
  cell.manual_state ?? autoState(cell, threshold);

/** Cœurs des cellules comparés au seuil. Chaque clic : état inverse, puis supprimée, puis automatique. */
export function nextManual(cell: Cell, threshold: number | null): State | null {
  const opposite = autoState(cell, threshold) === "pos" ? "neg" : "pos";
  const cycle: (State | null)[] = [null, opposite, "deleted"];
  const index = cycle.indexOf(cell.manual_state);
  return index === -1 ? null : (cycle[(index + 1) % cycle.length] ?? null);
}

export function countCells(cells: Cell[], threshold: number | null) {
  const kept = cells.filter((c) => c.manual_state !== "deleted");
  const positives = threshold === null ? null : kept.filter((c) => stateOf(c, threshold) === "pos").length;
  return {
    total: kept.length,
    positives,
    pct: positives === null || kept.length === 0 ? null : (100 * positives) / kept.length,
    corrections: cells.filter((c) => c.manual_state !== null || c.added).length,
  };
}
