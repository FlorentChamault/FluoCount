"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api";
import { meanPct, plural } from "@/lib/format";
import type { Project } from "@/lib/types";

import { TextField } from "./AccountForm";
import { FormDialog } from "./controls";

export function AddSubProject({ parentId }: { parentId: string }) {
  const router = useRouter();
  return (
    <FormDialog
      trigger="Ajouter un sous-projet"
      title="Nouveau sous-projet"
      action="Créer le sous-projet"
      onSubmit={async (value) => {
        const json = { name: value("name"), parent_id: parentId };
        const created = await api<Project>("projects", { method: "POST", json });
        router.push(`/projets/${created.id}`);
      }}
    >
      <TextField label="Nom" name="name" maxLength={200} placeholder="ex. Essai du 4 novembre" autoFocus />
      <p className="text-sm text-soft">
        Il aura ses propres images et ses propres résultats. Il part des réglages actuels de ce projet.
      </p>
    </FormDialog>
  );
}

/** Les fichiers d'un projet comprennent ses sous-projets. */
export function Downloads({ project }: { project: Project }) {
  const ready =
    project.pairs.some((p) => p.total !== null) || project.children.some((c) => c.conditions.some((k) => k.n_pairs > 0));
  if (!ready) return null;
  return (
    <div className="flex flex-wrap gap-2">
      <a href={`/api/projects/${project.id}/export.xlsx`} download className="btn-quiet">
        Exporter en Excel
      </a>
      <a href={`/api/projects/${project.id}/images.zip`} download className="btn-quiet">
        Télécharger les images annotées
      </a>
    </div>
  );
}

export function SubProjects({ project, showDownloads }: { project: Project; showDownloads: boolean }) {
  return (
    <section className="space-y-4" aria-labelledby="sub-title">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 id="sub-title" className="text-lg font-semibold">
            Sous-projets
          </h2>
          <p className="text-sm text-soft">Les téléchargements de ce projet réunissent aussi ses sous-projets.</p>
        </div>
        {showDownloads && <Downloads project={project} />}
      </div>
      <ul className="card divide-y divide-line">
        {project.children.map((child) => (
          <li key={child.id} data-testid="sub-project">
            <Link href={`/projets/${child.id}`} className="grid gap-x-6 gap-y-1 px-5 py-4 hover:bg-paper sm:grid-cols-2">
              <span className="min-w-0">
                <span className="font-medium break-words">{child.name}</span>
                <span className="ml-3 text-sm text-soft">
                  {child.n_pairs === 0 ? "Aucune image" : plural(child.n_pairs, "paire", "paires")}
                </span>
              </span>
              <span className="space-y-1 text-sm">
                {child.conditions.map((condition) => (
                  <span key={condition.id} className="flex justify-between gap-4">
                    <span className="min-w-0 text-soft">{condition.name}</span>
                    <span className="font-medium whitespace-nowrap tabular-nums">{meanPct(condition)}</span>
                  </span>
                ))}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
