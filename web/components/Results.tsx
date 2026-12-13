"use client";

import Link from "next/link";
import { Fragment } from "react";

import { int, meanPct, pct, plural } from "@/lib/format";
import type { Pair, Project } from "@/lib/types";

import { Confirm } from "./controls";
import { EditPair } from "./Edit";

interface Props {
  project: Project;
  busy: boolean;
  onAnalyse: (pairId: string) => void;
  onDelete: (pairId: string) => void;
  onChanged: () => Promise<void>;
}

const STATUS: Partial<Record<Pair["status"], string>> = {
  new: "À analyser",
  queued: "En attente",
  running: "Analyse en cours",
};

export function Results({ project, busy, onAnalyse, onDelete, onChanged }: Props) {
  return (
    <div className="card relative overflow-x-auto">
      <table className="w-full min-w-176 text-sm">
        <thead>
          <tr className="border-b border-line text-left text-soft [&>th]:px-4 [&>th]:py-3 [&>th]:font-medium">
            <th>Paire</th>
            <th className="text-right">Cellules</th>
            <th className="text-right">Positives</th>
            <th className="text-right">% positives</th>
            <th className="text-right">Corrections</th>
            <th>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        {project.conditions.map((condition) => {
          const pairs = project.pairs.filter((p) => p.condition_id === condition.id);
          return (
            <tbody key={condition.id} className="[&:not(:last-child)]:border-b [&:not(:last-child)]:border-line">
              <tr className="bg-mint [&>*]:px-4 [&>*]:py-3" data-testid="condition-row">
                <th scope="rowgroup" className="text-left font-semibold">
                  {condition.name}
                  <span className="ml-2 font-normal text-soft">{plural(condition.n_pairs, "paire analysée", "paires analysées")}</span>
                </th>
                <td className="text-right tabular-nums">{condition.n_pairs ? int(condition.total) : "–"}</td>
                <td className="text-right tabular-nums">{condition.n_pairs ? int(condition.positives) : "–"}</td>
                <td className="text-right font-semibold whitespace-nowrap tabular-nums" colSpan={1}>
                  {meanPct(condition)}
                </td>
                <td colSpan={2} className="text-soft">
                  {condition.sd_pct !== null && "moyenne ± écart-type"}
                </td>
              </tr>
              {pairs.map((pair) => (
                <Fragment key={pair.id}>
                  <tr className="border-t border-line [&>td]:px-4 [&>td]:py-2" data-testid="result-row">
                    <td>
                      <Link
                        href={`/projets/${project.id}/paires/${pair.id}`}
                        className="inline-flex min-h-10 items-center font-medium text-leaf-dark underline decoration-line underline-offset-4 hover:decoration-leaf"
                      >
                        {pair.name}
                      </Link>
                      {STATUS[pair.status] && <span className="ml-3 text-soft">{STATUS[pair.status]}</span>}
                      {pair.status === "failed" && <span className="ml-3 font-medium text-brick">Échec</span>}
                      {pair.stale && pair.status === "done" && <span className="ml-3 text-amber">Anciens réglages</span>}
                    </td>
                    <td className="text-right tabular-nums">{int(pair.total)}</td>
                    <td className="text-right tabular-nums">{int(pair.positives)}</td>
                    <td className="text-right font-medium tabular-nums">{pct(pair.pct)}</td>
                    <td className="text-right tabular-nums">{pair.corrections || "–"}</td>
                    <td className="text-right whitespace-nowrap">
                      <button
                        type="button"
                        className="min-h-10 px-2 text-leaf-dark hover:underline disabled:opacity-50"
                        disabled={busy}
                        aria-label={`Analyser ${pair.name}`}
                        onClick={() => onAnalyse(pair.id)}
                      >
                        {pair.total === null ? "Analyser" : "Relancer"}
                      </button>
                      <EditPair pair={pair} condition={condition.name} conditions={project.conditions} onSaved={onChanged} />
                      <Confirm
                        trigger="Supprimer"
                        triggerLabel={`Supprimer ${pair.name}`}
                        className="min-h-10 px-2 text-brick hover:underline disabled:opacity-50"
                        title={`Supprimer « ${pair.name} » ?`}
                        action="Supprimer la paire"
                        disabled={busy}
                        onConfirm={() => onDelete(pair.id)}
                      >
                        Ses deux images, ses résultats et ses corrections seront effacés du serveur. C’est irréversible.
                      </Confirm>
                    </td>
                  </tr>
                  {(pair.error || pair.warnings.length > 0) && (
                    <tr>
                      <td colSpan={6} className="px-4 pb-3">
                        {pair.error && <p className="text-brick">{pair.error}</p>}
                        {pair.warnings.length > 0 && (
                          <details className="text-amber">
                            <summary>{plural(pair.warnings.length, "point à vérifier", "points à vérifier")}</summary>
                            <ul className="mt-1 max-w-prose list-disc space-y-1 pl-5">
                              {pair.warnings.map((w) => (
                                <li key={w.code}>{w.message}</li>
                              ))}
                            </ul>
                          </details>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          );
        })}
      </table>
    </div>
  );
}
