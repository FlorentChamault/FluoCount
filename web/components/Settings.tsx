"use client";

import { useState } from "react";

import type { Method, Pair, Params } from "@/lib/types";

import { NumberField, Slider } from "./controls";

const CELLPOSE_DEFAULT = 30; // taille de cellule supposée par Cellpose quand rien n'est réglé
const BOX = 260;

interface Props {
  params: Params;
  sample: Pair | undefined;
  disabled: boolean;
  onChange: (change: Partial<Params>) => void;
}

export function Settings({ params, sample, disabled, onChange }: Props) {
  const [diameter, setDiameter] = useState<number | null>(null);
  const [k, setK] = useState<number | null>(null);
  const shownDiameter = diameter ?? params.diameter ?? CELLPOSE_DEFAULT;
  const shownK = k ?? params.k;

  return (
    <fieldset disabled={disabled} className="grid gap-8 disabled:opacity-60 lg:grid-cols-2">
      <legend className="sr-only">Réglages du projet</legend>
      <div>
        <h3 className="font-semibold">Trouver les cellules</h3>
        <p className="mt-1 max-w-prose text-sm text-soft">
          Réglez le cercle pour qu’il soit un peu plus grand qu’une cellule. C’est le réglage le plus important. Faites
          glisser l’image pour comparer avec d’autres cellules.
        </p>
        <div className="mt-4 flex flex-wrap gap-5">
          {sample && <DiameterPreview pair={sample} diameter={shownDiameter} />}
          <div className="min-w-52 flex-1 space-y-4">
            <Slider
              label="Diamètre des cellules"
              min={10}
              max={300}
              step={2}
              value={shownDiameter}
              display={params.diameter === null && diameter === null ? "Non réglé" : `${shownDiameter} pixels`}
              onLive={setDiameter}
              onCommit={(value) => {
                setDiameter(null);
                onChange({ diameter: value });
              }}
            />
            <label className="flex min-h-10 items-center gap-3 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-leaf"
                checked={params.exclude_border}
                onChange={(e) => onChange({ exclude_border: e.target.checked })}
              />
              Ignorer les cellules coupées par le bord
            </label>
          </div>
        </div>
      </div>

      <div>
        <h3 className="font-semibold">Décider si une cellule est positive</h3>
        <p className="mt-1 max-w-prose text-sm text-soft">
          Le même seuil s’applique à toutes les images du projet. Les résultats changent tout de suite, sans relancer
          l’analyse.
        </p>
        <div className="mt-4 space-y-4">
          <label className="block text-sm">
            Méthode
            <select
              className="field mt-1"
              value={params.method}
              onChange={(e) => {
                const method = e.target.value as Method;
                const value = params.value ?? sample?.threshold ?? 100;
                onChange(method === "absolu" ? { method, value: Math.round(value) } : { method });
              }}
            >
              <option value="ratio_fond">Par rapport au fond de l’image (conseillé)</option>
              <option value="absolu">Intensité fixe</option>
              <option value="otsu">Automatique, image par image (Otsu)</option>
            </select>
          </label>
          {params.method === "ratio_fond" && (
            <>
              <Slider
                label="Seuil"
                min={1}
                max={6}
                step={0.05}
                value={shownK}
                display={`${shownK.toLocaleString("fr-FR")} × le fond`}
                onLive={setK}
                onCommit={(value) => {
                  setK(null);
                  onChange({ k: value });
                }}
              />
              <p className="text-sm text-soft">
                Une cellule est positive si son centre est au moins {shownK.toLocaleString("fr-FR")} fois plus lumineuse que le fond. Ouvrez une
                paire pour ajuster ce seuil en regardant l’image.
              </p>
            </>
          )}
          {params.method === "absolu" && (
            <NumberField
              label="Intensité minimale d’une cellule positive"
              value={params.value}
              min={0}
              onCommit={(value) => onChange({ value })}
            />
          )}
          {params.method === "otsu" && (
            <p className="text-sm text-soft">
              Le seuil change d’une image à l’autre. Une image sans aucune cellule positive en aura quand même :
              déconseillé pour comparer des conditions.
            </p>
          )}
        </div>
      </div>

      <details className="lg:col-span-2">
        <summary className="min-h-10 text-sm font-medium text-leaf-dark">Réglages avancés</summary>
        <div className="mt-3 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          <NumberField label="Aire minimale (pixels)" nullable min={0} value={params.area_min} hint="Ignore les débris plus petits." onCommit={(v) => onChange({ area_min: v })} />
          <NumberField label="Aire maximale (pixels)" nullable min={1} value={params.area_max} hint="Ignore les amas plus gros." onCommit={(v) => onChange({ area_max: v })} />
          <NumberField label="Taille d’un pixel (µm)" nullable min={0.001} max={100} step={0.001} value={params.pixel_um} hint="Pour obtenir les aires en µm². Sinon, celle du fichier est utilisée." onCommit={(v) => onChange({ pixel_um: v })} />
          <NumberField label="Sensibilité de détection" min={-6} max={6} step={0.5} value={params.cellprob_threshold} hint="Plus bas : davantage de cellules trouvées. Défaut : -2." onCommit={(v) => v !== null && onChange({ cellprob_threshold: v })} />
          <NumberField label="Tolérance sur la forme" min={0} max={3} step={0.1} value={params.flow_threshold} hint="Plus haut : formes irrégulières acceptées. Défaut : 0,8." onCommit={(v) => v !== null && onChange({ flow_threshold: v })} />
          <NumberField label="Décalage maximal entre les images (pixels)" min={0} max={500} value={params.max_shift_px} hint="Au-delà, les images ne sont pas réalignées." onCommit={(v) => v !== null && onChange({ max_shift_px: v })} />
        </div>
      </details>
    </fieldset>
  );
}

/** Un cercle du diamètre choisi, posé sur une vraie image du projet à l'échelle 1. */
function DiameterPreview({ pair, diameter }: { pair: Pair; diameter: number }) {
  const [center, setCenter] = useState({ x: 0.5, y: 0.5 });
  const scale = Math.min(1, (BOX * 0.8) / diameter);
  const width = pair.width * scale;
  const height = pair.height * scale;
  const place = (size: number, at: number) => Math.min(0, Math.max(BOX - size, BOX / 2 - size * at));
  return (
    <div
      className="relative shrink-0 cursor-move touch-none overflow-hidden rounded-lg bg-night"
      style={{ width: BOX, height: BOX }}
      onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
      onPointerMove={(e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
        const clamp = (value: number, size: number) => Math.min(1 - BOX / 2 / size, Math.max(BOX / 2 / size, value));
        setCenter((c) => ({ x: clamp(c.x - e.movementX / width, width), y: clamp(c.y - e.movementY / height, height) }));
      }}
    >
      <img
        src={`/api/pairs/${pair.id}/image/gris`}
        alt={`Extrait de ${pair.name}`}
        draggable={false}
        className="absolute max-w-none"
        style={{ width, height, left: place(width, center.x), top: place(height, center.y) }}
      />
      <svg className="pointer-events-none absolute inset-0" width={BOX} height={BOX} aria-hidden="true">
        <circle cx={BOX / 2} cy={BOX / 2} r={(diameter * scale) / 2} fill="none" stroke="#000" strokeWidth="5" opacity="0.5" />
        <circle cx={BOX / 2} cy={BOX / 2} r={(diameter * scale) / 2} fill="none" stroke="var(--color-pos)" strokeWidth="2.5" />
      </svg>
    </div>
  );
}
