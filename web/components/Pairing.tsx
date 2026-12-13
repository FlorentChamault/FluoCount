"use client";

import { type DragEvent, useCallback, useEffect, useState } from "react";

import { api, messageOf } from "@/lib/api";
import { plural } from "@/lib/format";
import type { ImageFile, Kind, Proposal } from "@/lib/types";

import { Notice } from "./ui";

interface Row {
  key: number;
  name: string;
  condition: string;
  reason: string | null;
  files: Record<Kind, string | null>;
  channels: Record<Kind, string | null>;
}

const KINDS: Kind[] = ["gris", "fluo"];
const KIND_LABEL: Record<Kind, string> = { gris: "Lumière blanche", fluo: "Fluo" };
const REASON: Record<string, string> = {
  nom: "Noms semblables",
  heure: "Prises au même moment",
  "fichier unique": "Même fichier, deux canaux",
};
const ROLE_SOURCE: Record<string, string> = {
  microscope: "indiqué par le microscope",
  nom: "d’après le nom du fichier",
  aspect: "d’après l’aspect de l’image",
};
const DRAG = "text/fluocount-file";
let lastKey = 0;

function newRow(files: Row["files"], rest: Partial<Row> = {}): Row {
  return { key: ++lastKey, name: "", condition: "", reason: null, files, channels: { gris: null, fluo: null }, ...rest };
}

const stem = (name: string) => name.replace(/\.(ome\.)?[^.]+$/i, "");

interface Props {
  projectId: string;
  version: number;
  conditions: string[];
  onCreated: () => void;
}

export function Pairing({ projectId, version, conditions, onCreated }: Props) {
  const [files, setFiles] = useState<ImageFile[]>([]);
  const [rows, setRows] = useState<Row[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const data = await api<{ files: ImageFile[]; proposals: Proposal[] }>(`projects/${projectId}/pairing`);
    setFiles(data.files);
    setRows((current) => {
      // On garde ce que l'utilisateur a déjà arrangé, et on n'ajoute que les nouvelles propositions.
      const known = new Set(data.files.map((f) => f.id));
      const kept = current.filter((r) => KINDS.every((k) => r.files[k] === null || known.has(r.files[k])));
      const used = new Set(kept.flatMap((r) => [r.files.gris, r.files.fluo]));
      const condition = kept.at(-1)?.condition ?? "";
      const added = data.proposals
        .filter((p) => !used.has(p.gris_file_id) && !used.has(p.fluo_file_id))
        .map((p) =>
          newRow({ gris: p.gris_file_id, fluo: p.fluo_file_id }, {
            name: p.name,
            reason: p.reason,
            condition,
            channels: p.gris_file_id === p.fluo_file_id ? { gris: "0", fluo: "1" } : { gris: null, fluo: null },
          }),
        );
      return [...kept, ...added];
    });
  }, [projectId]);

  useEffect(() => {
    load().catch((e: unknown) => setErrors([messageOf(e)]));
  }, [load, version]);

  if (files.length === 0) return errors.length > 0 ? <Notice tone="error">{errors.join(" ")}</Notice> : null;

  const byId = new Map(files.map((f) => [f.id, f]));
  const used = new Set(rows.flatMap((r) => [r.files.gris, r.files.fluo]));
  const free = files.filter((f) => !used.has(f.id));
  const complete = rows.filter((r) => r.files.gris && r.files.fluo);
  const ready = complete.length > 0 && complete.every((r) => r.condition.trim());

  const edit = (key: number, change: Partial<Row>) =>
    setRows((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));

  /** Dépose une image dans une case ; si elle venait d'une autre case, les deux sont échangées. */
  function assign(key: number, kind: Kind, fileId: string | null) {
    setRows((all) => {
      const displaced = all.find((r) => r.key === key)?.files[kind] ?? null;
      return all.map((row) => {
        const next = { ...row.files };
        for (const k of KINDS) {
          if (row.key === key && k === kind) next[k] = fileId;
          else if (fileId !== null && row.files[k] === fileId) next[k] = displaced;
        }
        const changed = KINDS.some((k) => next[k] !== row.files[k]);
        const name = row.name || (row.key === key && fileId ? stem(byId.get(fileId)?.name ?? "") : "");
        return changed ? { ...row, name, files: next, reason: null, channels: { gris: null, fluo: null } } : row;
      });
    });
  }

  async function create() {
    setBusy(true);
    setErrors([]);
    try {
      const result = await api<{ created: number; errors: { name: string; message: string }[] }>(`projects/${projectId}/pairs`, {
        method: "POST",
        json: complete.map((r) => ({
          name: r.name.trim() || stem(byId.get(r.files.gris ?? "")?.name ?? "Paire"),
          condition: r.condition,
          gris_file_id: r.files.gris,
          fluo_file_id: r.files.fluo,
          gris_channel: r.channels.gris,
          fluo_channel: r.channels.fluo,
        })),
      });
      setErrors(result.errors.map((e) => `${e.name} : ${e.message}`));
      await load();
      if (result.created > 0) onCreated();
    } catch (e) {
      setErrors([messageOf(e)]);
    } finally {
      setBusy(false);
    }
  }

  async function removeFile(id: string) {
    try {
      await api(`files/${id}`, { method: "DELETE" });
      await load();
    } catch (e) {
      setErrors([messageOf(e)]);
    }
  }

  function dropProps(key: number, kind: Kind) {
    return {
      onDragOver: (e: DragEvent) => {
        if (e.dataTransfer.types.includes(DRAG)) e.preventDefault();
      },
      onDrop: (e: DragEvent) => {
        e.preventDefault();
        const id = e.dataTransfer.getData(DRAG);
        if (id) assign(key, kind, id);
      },
    };
  }

  function slot(row: Row, kind: Kind) {
    const file = byId.get(row.files[kind] ?? "");
    const channels = file?.info.n_channels ?? 1;
    const doubtful = file?.role_source === "aspect";
    return (
      <div className="min-w-0 space-y-2" {...dropProps(row.key, kind)}>
        <div className="flex items-baseline justify-between gap-2 text-sm">
          <span className="font-medium">{KIND_LABEL[kind]}</span>
          {file && <span className="truncate text-xs text-soft">{ROLE_SOURCE[file.role_source ?? ""]}</span>}
        </div>
        {file ? (
          <Thumb file={file} className="aspect-4/3 w-full" />
        ) : (
          <div className="grid aspect-4/3 w-full place-items-center rounded-lg border-2 border-dashed border-line p-3 text-center text-sm text-soft">
            Glissez une image ici
          </div>
        )}
        <select
          className="field"
          aria-label={`Image ${KIND_LABEL[kind]} de ${row.name || "la nouvelle paire"}`}
          value={row.files[kind] ?? ""}
          onChange={(e) => assign(row.key, kind, e.target.value || null)}
        >
          <option value="">Choisir une image</option>
          {files
            .filter((f) => f.id === row.files[kind] || !used.has(f.id))
            .map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
        </select>
        {file && channels > 1 && (
          <select
            className="field"
            aria-label={`Canal ${KIND_LABEL[kind]}`}
            value={row.channels[kind] ?? ""}
            onChange={(e) => edit(row.key, { channels: { ...row.channels, [kind]: e.target.value || null } })}
          >
            <option value="">Canal automatique</option>
            {Array.from({ length: channels }, (_, i) => (
              <option key={i} value={String(i)}>
                Canal {i + 1}
                {file.info.channel_names?.[i] ? ` (${file.info.channel_names[i]})` : ""}
              </option>
            ))}
          </select>
        )}
        {doubtful && <p className="text-xs text-amber">Type deviné d’après l’aspect : vérifiez que c’est la bonne image.</p>}
      </div>
    );
  }

  return (
    <section aria-labelledby="pairing-title" className="card p-5 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-xl">
          <h2 id="pairing-title" className="text-lg font-semibold">
            Vérifiez les paires
          </h2>
          <p className="mt-1 text-sm text-soft">
            Chaque paire réunit deux photos du même champ. Corrigez si besoin en glissant une image dans une autre case.
          </p>
        </div>
        {rows.length > 1 && (
          <label className="w-full text-sm sm:w-72">
            Même condition pour toutes
            <input
              className="field mt-1"
              list="conditions"
              placeholder="ex. traitées"
              onChange={(e) => setRows((all) => all.map((r) => ({ ...r, condition: e.target.value })))}
            />
          </label>
        )}
      </div>
      <datalist id="conditions">
        {conditions.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>

      <ul className="mt-5 divide-y divide-line border-y border-line">
        {rows.map((row) => (
          <li key={row.key} className="grid gap-5 py-5 md:grid-cols-[14rem_1fr]" data-testid="pair-row">
            <div className="space-y-3">
              <label className="block text-sm">
                Nom de la paire
                <input className="field mt-1" value={row.name} onChange={(e) => edit(row.key, { name: e.target.value })} />
              </label>
              <label className="block text-sm">
                Condition
                <input
                  className="field mt-1"
                  list="conditions"
                  required
                  placeholder="ex. traitées, contrôle"
                  value={row.condition}
                  onChange={(e) => edit(row.key, { condition: e.target.value })}
                />
              </label>
              {row.reason && <p className="text-sm text-leaf-dark">{REASON[row.reason] ?? row.reason}</p>}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() =>
                    edit(row.key, {
                      files: { gris: row.files.fluo, fluo: row.files.gris },
                      channels: { gris: row.channels.fluo, fluo: row.channels.gris },
                    })
                  }
                >
                  Inverser
                </button>
                <button type="button" className="btn-quiet" onClick={() => setRows((all) => all.filter((r) => r.key !== row.key))}>
                  Séparer
                </button>
              </div>
            </div>
            <div className="grid max-w-2xl grid-cols-2 gap-4">
              {slot(row, "gris")}
              {slot(row, "fluo")}
            </div>
          </li>
        ))}
      </ul>

      {free.length > 0 && (
        <div className="mt-5">
          <h3 className="text-sm font-semibold">{plural(free.length, "image sans paire", "images sans paire")}</h3>
          <ul className="mt-3 flex flex-wrap gap-4">
            {free.map((f) => (
              <li key={f.id} className="w-36 text-xs">
                <Thumb file={f} className="aspect-4/3 w-full" />
                <p className="mt-1 truncate" title={f.name}>
                  {f.name}
                </p>
                <button type="button" className="min-h-8 text-brick underline" onClick={() => void removeFile(f.id)}>
                  Supprimer
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-5 space-y-4">
        {errors.length > 0 && (
          <Notice tone="error">
            <ul>
              {errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          </Notice>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-primary" disabled={!ready || busy} onClick={() => void create()}>
            {busy ? "Enregistrement…" : `Valider ${plural(complete.length, "paire", "paires")}`}
          </button>
          {free.length > 0 && (
            <button type="button" className="btn-quiet" onClick={() => setRows((all) => [...all, newRow({ gris: null, fluo: null }, { condition: all.at(-1)?.condition ?? "" })])}>
              Former une paire à la main
            </button>
          )}
          {complete.length > 0 && !ready && <p className="text-sm text-soft">Indiquez la condition de chaque paire pour continuer.</p>}
        </div>
      </div>
    </section>
  );
}

function Thumb({ file, className }: { file: ImageFile; className: string }) {
  return (
    <img
      src={`/api/files/${file.id}/thumb`}
      alt={file.name}
      draggable
      loading="lazy"
      onDragStart={(e) => {
        e.dataTransfer.setData(DRAG, file.id);
        e.dataTransfer.effectAllowed = "move";
      }}
      className={`cursor-grab rounded-lg bg-night object-cover ${className}`}
    />
  );
}
