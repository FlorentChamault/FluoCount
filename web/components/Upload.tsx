"use client";

import { useRef, useState } from "react";

import { messageOf } from "@/lib/api";
import { plural, size } from "@/lib/format";
import { uploadFile } from "@/lib/upload";

import { Progress } from "./ui";

interface Item {
  key: string;
  file: File;
  ratio: number;
  done: boolean;
  error: string | null;
}

const PARALLEL = 2;

export function Upload({ projectId, compact, onUploaded }: { projectId: string; compact: boolean; onUploaded: () => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const patch = (key: string, change: Partial<Item>) =>
    setItems((all) => all.map((i) => (i.key === key ? { ...i, ...change } : i)));

  async function send(queue: Item[]) {
    const waiting = [...queue];
    const lane = async () => {
      for (let item = waiting.shift(); item; item = waiting.shift()) {
        const { key, file } = item;
        try {
          await uploadFile(projectId, file, (ratio) => patch(key, { ratio }));
          patch(key, { done: true });
        } catch (error) {
          patch(key, { error: messageOf(error) });
        }
      }
    };
    await Promise.all(Array.from({ length: PARALLEL }, lane));
    onUploaded();
  }

  function add(files: File[]) {
    if (files.length === 0) return;
    const added = files.map((file) => ({ key: crypto.randomUUID?.() ?? `${file.name}-${Math.random()}`, file, ratio: 0, done: false, error: null }));
    setItems((all) => [...all.filter((i) => !i.done && !i.error), ...added]);
    void send(added);
  }

  const active = items.filter((i) => !i.done && !i.error);
  const failed = items.filter((i) => i.error);
  return (
    <section aria-label="Ajouter des images">
      <div
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes("Files")) return;
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          add([...e.dataTransfer.files]);
        }}
        className={`flex flex-wrap items-center justify-center gap-x-6 gap-y-3 rounded-xl border-2 border-dashed px-6 text-center transition-colors ${
          over ? "border-leaf bg-mint" : "border-line bg-card"
        } ${compact ? "py-4" : "flex-col py-14"}`}
      >
        <div>
          <p className={compact ? "text-sm font-medium" : "text-lg font-semibold"}>
            Glissez vos images ici{compact ? " pour en ajouter" : ""}
          </p>
          <p className="mt-1 text-sm text-soft">
            Les images en lumière blanche et en fluo ensemble : les paires sont retrouvées toutes seules.
            {!compact && " Format TIFF d’origine de préférence."}
          </p>
        </div>
        <button type="button" className={compact ? "btn-quiet" : "btn-primary"} onClick={() => input.current?.click()}>
          Choisir des fichiers
        </button>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          data-testid="file-input"
          accept=".tif,.tiff,.png,.jpg,.jpeg"
          onChange={(e) => {
            add([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
      </div>
      {active.length > 0 && (
        <ul className="card mt-3 divide-y divide-line" aria-label="Envois en cours">
          {active.map((i) => (
            <li key={i.key} className="space-y-2 px-4 py-3 text-sm">
              <div className="flex justify-between gap-4">
                <span className="min-w-0 truncate">{i.file.name}</span>
                <span className="shrink-0 text-soft tabular-nums">
                  {size(i.file.size)} · {i.ratio >= 1 ? "vérification" : `${Math.floor(i.ratio * 100)} %`}
                </span>
              </div>
              <Progress value={i.ratio * 100} label={`Envoi de ${i.file.name}`} />
            </li>
          ))}
        </ul>
      )}
      {failed.length > 0 && (
        <div role="alert" className="mt-3 rounded-lg bg-blush px-4 py-3 text-sm text-brick">
          <div className="flex items-start justify-between gap-4">
            <p className="font-medium">{plural(failed.length, "image n’a pas été ajoutée", "images n’ont pas été ajoutées")}</p>
            <button
              type="button"
              className="font-semibold underline"
              onClick={() => {
                const again = failed.map((i) => ({ ...i, error: null }));
                setItems((all) => all.map((i) => (i.error ? { ...i, error: null } : i)));
                void send(again);
              }}
            >
              Réessayer
            </button>
          </div>
          <ul className="mt-1 space-y-1">
            {failed.map((i) => (
              <li key={i.key}>
                {i.file.name} : {i.error}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
