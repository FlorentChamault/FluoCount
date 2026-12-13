"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { Header, Loading, Notice } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { date, plural } from "@/lib/format";
import type { Project, ProjectSummary } from "@/lib/types";
import { useResource } from "@/lib/useResource";

export default function ProjectsPage() {
  const router = useRouter();
  const { data: projects, error, setError } = useResource<ProjectSummary[]>("projects");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  async function create(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      const project = await api<Project>("projects", { method: "POST", json: { name } });
      router.push(`/projets/${project.id}`);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  }

  return (
    <>
      <Header />
      <main className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <h1 className="text-2xl font-semibold tracking-tight">Vos projets</h1>
          <form onSubmit={create} className="flex w-full gap-2 sm:w-auto">
            <input
              className="field sm:w-72"
              aria-label="Nom du nouveau projet"
              placeholder="Nom du projet, ex. Transfection GFP"
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
            />
            <button className="btn-primary shrink-0" disabled={busy || !name.trim()}>
              Créer
            </button>
          </form>
        </div>
        {error && <Notice tone="error">{error}</Notice>}
        {!projects && !error && <Loading />}
        {projects?.length === 0 && (
          <p className="card p-8 text-center text-soft">
            Aucun projet pour l’instant. Donnez-lui un nom ci-dessus, puis ajoutez vos images.
          </p>
        )}
        {projects && projects.length > 0 && (
          <ul className="card divide-y divide-line">
            {projects
              .filter((p) => p.parent_id === null)
              .map((p) => {
                const children = projects.filter((c) => c.parent_id === p.id).reverse(); // du plus ancien au plus récent
                return (
                  <li key={p.id} data-testid="project">
                    <ProjectLink project={p} className="px-5 py-4 font-medium" />
                    {children.length > 0 && (
                      <ul className="mb-3 ml-7 border-l-2 border-line" aria-label={`Sous-projets de ${p.name}`}>
                        {children.map((c) => (
                          <li key={c.id}>
                            <ProjectLink project={c} className="py-2 pr-5 pl-4" />
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                );
              })}
          </ul>
        )}
      </main>
    </>
  );
}

function ProjectLink({ project: p, className }: { project: ProjectSummary; className: string }) {
  return (
    <Link
      href={`/projets/${p.id}`}
      className={`flex min-h-10 flex-wrap items-center justify-between gap-x-6 gap-y-1 hover:bg-paper ${className}`}
    >
      <span className="min-w-0 break-words">{p.name}</span>
      <span className="text-sm font-normal text-soft tabular-nums">
        {p.n_pairs === 0
          ? "Aucune image"
          : `${plural(p.n_pairs, "paire", "paires")}, ${plural(p.n_done, "analysée", "analysées")}`}
        {" · "}
        {date(p.created_at)}
      </span>
    </Link>
  );
}
