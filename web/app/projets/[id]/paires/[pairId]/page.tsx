"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Slider } from "@/components/controls";
import { Loading, Notice } from "@/components/ui";
import { type Contrast, type Mode, pendingSpots, Viewer } from "@/components/Viewer";
import { api, messageOf } from "@/lib/api";
import { countCells, nextManual, thresholdOf } from "@/lib/classify";
import { int, pct, plural } from "@/lib/format";
import type { Cell, Kind, PairDetail, Params, Project } from "@/lib/types";
import { useResource } from "@/lib/useResource";

const MODES: [Mode, string][] = [
  ["gris", "Blanche"],
  ["fluo", "Fluo"],
  ["superposition", "Les deux"],
];

export default function PairPage() {
  const { id, pairId } = useParams<{ id: string; pairId: string }>();
  const projectResource = useResource<Project>(`projects/${id}`);
  const pairResource = useResource<PairDetail>(`pairs/${pairId}`);
  const { data: project } = projectResource;
  const { data: pair } = pairResource;
  const error = pairResource.error ?? projectResource.error;

  const [mode, setMode] = useState<Mode>("superposition");
  const [opacity, setOpacity] = useState(0.7);
  const [contours, setContours] = useState(true);
  const [contrast, setContrast] = useState<Contrast | null>(null); // enregistré au relâchement
  const [live, setLive] = useState<Partial<Params>>({});
  const [adding, setAdding] = useState(false);
  const [addSize, setAddSize] = useState<number | null>(null);

  useEffect(() => setContrast(pair?.contrast ?? null), [pair?.id, pair?.contrast]);

  if (!project || !pair || !contrast) {
    return (
      <main className="night grid min-h-dvh place-items-center p-6">
        {error ? <Notice tone="error">{error}</Notice> : <Loading />}
      </main>
    );
  }

  const params = { ...project.params, ...live };
  const threshold = thresholdOf(pair, params);
  const counts = countCells(pair.cells, threshold);
  const analysed = pair.total !== null;
  const index = project.pairs.findIndex((p) => p.id === pair.id);
  const spots = pendingSpots(pair).length;
  const diameters = pair.cells.map((c) => 2 * Math.sqrt(c.area_px / Math.PI)).sort((a, b) => a - b);
  const sizeToAdd = addSize ?? Math.round(diameters[Math.floor(diameters.length / 2)] ?? 40);
  // Plage d'affichage resserrée autour du fond : une cellule très pâle devient visible.
  const faint: [number, number] | null = pair.background ? [pair.background * 0.9, pair.background * 4] : null;
  const faintShown = faint !== null && contrast.fluo[1] === faint[1];
  const neighbour = (step: number) => project.pairs[index + step];

  async function saveParams(change: Partial<Params>) {
    if (!project) return;
    try {
      const saved = await api<Project>(`projects/${id}`, { method: "PATCH", json: { params: { ...project.params, ...change } } });
      projectResource.setData(saved);
    } catch (e) {
      projectResource.setError(messageOf(e));
    }
    setLive({});
  }

  async function add(point: { x: number; y: number }) {
    try {
      const cell = await api<Cell>(`pairs/${pairId}/cells`, { method: "POST", json: { ...point, diameter: sizeToAdd } });
      pairResource.setData((current) => current && { ...current, cells: [...current.cells, cell] });
      pairResource.setError(null);
    } catch (e) {
      pairResource.setError(messageOf(e));
    }
  }

  async function removeAdded(cell: Cell) {
    const keep = (cells: Cell[]) => cells.filter((c) => c.label !== cell.label);
    try {
      await api(`pairs/${pairId}/cells/${cell.label}`, { method: "DELETE" });
      pairResource.setData((current) => current && { ...current, cells: keep(current.cells) });
    } catch (e) {
      pairResource.setError(messageOf(e));
    }
  }

  async function correct(cell: Cell) {
    const apply = (state: Cell["manual_state"]) =>
      pairResource.setData((current) =>
        current && { ...current, cells: current.cells.map((c) => (c.label === cell.label ? { ...c, manual_state: state } : c)) },
      );
    const next = nextManual(cell, threshold);
    if (cell.added && next === "deleted") return removeAdded(cell);
    apply(next);
    try {
      const saved = await api<{ otsu_threshold: number | null }>(`pairs/${pairId}/cells/${cell.label}`, {
        method: "PATCH",
        json: { manual_state: next },
      });
      pairResource.setData((current) => current && { ...current, otsu_threshold: saved.otsu_threshold });
    } catch (e) {
      apply(cell.manual_state);
      pairResource.setError(`Correction non enregistrée. ${messageOf(e)}`);
    }
  }

  return (
    <main className="night flex min-h-dvh flex-col lg:h-dvh">
      <header className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-night-line px-4 py-2 text-sm">
        <Link href={`/projets/${id}`} className="inline-flex min-h-10 items-center text-night-soft hover:text-white">
          ← {project.name}
        </Link>
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold">{pair.name}</h1>
        {project.pairs.length > 1 && (
          <nav className="flex items-center gap-1" aria-label="Paires du projet">
            <PairLink projectId={id} target={neighbour(-1)?.id}>
              Précédente
            </PairLink>
            <span className="px-1 text-night-soft tabular-nums">
              {index + 1} / {project.pairs.length}
            </span>
            <PairLink projectId={id} target={neighbour(1)?.id}>
              Suivante
            </PairLink>
          </nav>
        )}
      </header>

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="h-[62dvh] min-w-0 lg:h-auto lg:flex-1">
          <Viewer key={pair.id} {...{ pair, mode, opacity, contours, contrast, threshold }} adding={adding ? sizeToAdd : null} onCell={(c) => void correct(c)} onAdd={(p) => void add(p)} />
        </div>

        <aside className="space-y-6 overflow-y-auto border-night-line bg-night-2 p-5 max-lg:border-t lg:w-80 lg:border-l">
          {error && <Notice tone="error">{error}</Notice>}
          {analysed ? (
            <section aria-label="Résultat">
              <p className="text-5xl font-semibold tracking-tight tabular-nums" data-testid="pct">
                {pct(counts.pct)}
              </p>
              <p className="mt-1 text-sm text-night-soft" data-testid="counts">
                {plural(counts.positives ?? 0, "cellule positive", "cellules positives")} sur {int(counts.total)}
              </p>
              <p className="mt-3 text-sm" data-testid="corrections">
                {counts.corrections === 0
                  ? "Cliquez sur une cellule pour corriger son état."
                  : plural(counts.corrections, "correction manuelle", "corrections manuelles")}
              </p>
            </section>
          ) : (
            <p className="text-sm text-night-soft">
              Cette paire n’a pas encore été analysée. Lancez l’analyse depuis la page du projet.
            </p>
          )}

          {analysed && contours && (
            <section aria-label="Cellules manquées" className="space-y-3">
              {spots > 0 && (
                <p className="text-sm text-[#ffd24a]" data-testid="spots">
                  {plural(spots, "tache verte", "taches vertes")} hors des cellules, en pointillé jaune. Cliquez dessus si
                  c’est une cellule.
                </p>
              )}
              <button
                type="button"
                aria-pressed={adding}
                className="min-h-10 w-full rounded-lg border border-night-line px-4 text-sm font-semibold hover:bg-night-line aria-pressed:border-[#ffd24a] aria-pressed:bg-night-line"
                onClick={() => setAdding((on) => !on)}
              >
                {adding ? "Terminer les ajouts" : "Ajouter une cellule manquée"}
              </button>
              {adding && (
                <>
                  <Slider label="Taille du cercle" min={8} max={200} step={2} value={sizeToAdd} display={`${sizeToAdd} pixels`} onLive={setAddSize} />
                  <p className="text-sm text-night-soft">
                    Cliquez à l’endroit de la cellule. Sur une cellule en pointillé gris, c’est son vrai contour qui est
                    repris.
                  </p>
                </>
              )}
            </section>
          )}

          {analysed && (
            <section aria-label="Seuil" className="space-y-2">
              {params.method === "ratio_fond" && (
                <Slider
                  label="Seuil de positivité"
                  min={1}
                  max={6}
                  step={0.05}
                  value={params.k}
                  display={`${params.k.toLocaleString("fr-FR")} × le fond`}
                  onLive={(k) => setLive({ k })}
                  onCommit={(k) => void saveParams({ k })}
                />
              )}
              {params.method === "absolu" && (
                <Slider
                  label="Seuil de positivité"
                  min={Math.floor(pair.ranges.fluo[0])}
                  max={Math.ceil(Math.max(params.value ?? 0, ...pair.cells.map((c) => c.core_fluo)))}
                  step={1}
                  value={params.value ?? 0}
                  display={int(params.value)}
                  onLive={(value) => setLive({ value })}
                  onCommit={(value) => void saveParams({ value })}
                />
              )}
              {params.method === "otsu" && <p className="text-sm">Seuil automatique : {int(threshold)}</p>}
              <p className="text-sm text-night-soft">Le seuil vaut pour toutes les paires du projet.</p>
            </section>
          )}

          <section aria-label="Affichage" className="space-y-4">
            <div role="group" aria-label="Image affichée" className="grid grid-cols-3 gap-1 rounded-lg bg-night p-1">
              {MODES.map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={mode === value}
                  className="min-h-10 rounded-md text-sm aria-pressed:bg-night-line aria-pressed:font-semibold"
                  onClick={() => setMode(value)}
                >
                  {label}
                </button>
              ))}
            </div>
            {mode === "superposition" && (
              <Slider label="Intensité de la fluo" min={0} max={1} step={0.05} value={opacity} display={`${Math.round(opacity * 100)} %`} onLive={setOpacity} />
            )}
            {faint && mode !== "gris" && (
              <label className="flex min-h-10 items-center gap-3 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-[#5fd39b]"
                  checked={faintShown}
                  onChange={(e) => setContrast((c) => c && { ...c, fluo: e.target.checked ? faint : pair.contrast.fluo })}
                />
                Faire ressortir les cellules très pâles
              </label>
            )}
            <label className="flex min-h-10 items-center gap-3 text-sm">
              <input type="checkbox" className="size-4 accent-[#5fd39b]" checked={contours} onChange={(e) => setContours(e.target.checked)} />
              Afficher les contours
            </label>
            {contours && analysed && (
              <ul className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm text-night-soft">
                <Legend color="var(--color-pos)">Positive</Legend>
                <Legend color="var(--color-neg)">Négative</Legend>
                <Legend color="#a3aaa7" dashed>
                  Non comptée
                </Legend>
                <Legend color="#e8efec" thick>
                  À la main : trait épais
                </Legend>
              </ul>
            )}
          </section>

          <details>
            <summary className="min-h-10 text-sm font-medium">Contraste d’affichage</summary>
            <p className="mb-3 text-sm text-night-soft">N’a aucun effet sur les mesures.</p>
            {(["gris", "fluo"] as const).map((kind) => (
              <ContrastControl
                key={kind}
                label={kind === "gris" ? "Lumière blanche" : "Fluo"}
                range={pair.ranges[kind]}
                value={contrast[kind]}
                auto={pair.contrast[kind]}
                onChange={(next) => setContrast((c) => c && { ...c, [kind as Kind]: next })}
              />
            ))}
          </details>

          {pair.warnings.length > 0 && (
            <section>
              <h2 className="text-sm font-semibold">À vérifier</h2>
              <ul className="mt-2 space-y-2 text-sm text-[#f3cf85]">
                {pair.warnings.map((w) => (
                  <li key={w.code}>{w.message}</li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}

function PairLink({ projectId, target, children }: { projectId: string; target: string | undefined; children: string }) {
  const style = "inline-flex min-h-10 items-center rounded-lg px-3";
  return target ? (
    <Link href={`/projets/${projectId}/paires/${target}`} className={`${style} hover:bg-night-line`}>
      {children}
    </Link>
  ) : (
    <span className={`${style} opacity-40`}>{children}</span>
  );
}

function Legend({ color, dashed, thick, children }: { color: string; dashed?: boolean; thick?: boolean; children: string }) {
  return (
    <li className={`flex items-center gap-2 ${thick ? "col-span-2" : ""}`}>
      <span className="w-5 shrink-0" style={{ borderTop: `${thick ? 4 : 2}px ${dashed ? "dashed" : "solid"} ${color}` }} aria-hidden="true" />
      {children}
    </li>
  );
}

interface ContrastProps {
  label: string;
  range: [number, number];
  value: [number, number];
  auto: [number, number];
  onChange: (value: [number, number]) => void;
}

function ContrastControl({ label, range, value, auto, onChange }: ContrastProps) {
  const [draft, setDraft] = useState<[number, number] | null>(null);
  const [low, high] = draft ?? value;
  const step = Math.max(1, Math.round((range[1] - range[0]) / 500));
  const commit = (next: [number, number]) => {
    setDraft(null);
    onChange(next);
  };
  const shared = { min: Math.floor(range[0]), max: Math.ceil(range[1]), step };
  const withLow = (v: number): [number, number] => [Math.min(v, high - step), high];
  const withHigh = (v: number): [number, number] => [low, Math.max(v, low + step)];
  return (
    <div className="mb-5 space-y-2">
      <div className="flex items-center justify-between text-sm font-medium">
        {label}
        <button type="button" className="min-h-10 px-2 text-night-soft underline" onClick={() => commit(auto)}>
          Automatique
        </button>
      </div>
      <Slider label="Noir" {...shared} value={low} display={int(low)} onLive={(v) => setDraft(withLow(v))} onCommit={(v) => commit(withLow(v))} />
      <Slider label="Blanc" {...shared} value={high} display={int(high)} onLive={(v) => setDraft(withHigh(v))} onCommit={(v) => commit(withHigh(v))} />
    </div>
  );
}
