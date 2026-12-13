"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Confirm } from "@/components/controls";
import { EditProject } from "@/components/Edit";
import { Pairing } from "@/components/Pairing";
import { Results } from "@/components/Results";
import { Settings } from "@/components/Settings";
import { AddSubProject, Downloads, SubProjects } from "@/components/SubProjects";
import { Header, Loading, Notice, Progress } from "@/components/ui";
import { Upload } from "@/components/Upload";
import { api, messageOf } from "@/lib/api";
import { plural } from "@/lib/format";
import type { Params, Project } from "@/lib/types";
import { useResource } from "@/lib/useResource";

const POLL_MS = 2000;

function describe({ diameter, method, k, value }: Params): string {
  const threshold = {
    ratio_fond: `seuil ${k.toLocaleString("fr-FR")} × le fond`,
    absolu: `seuil ${(value ?? 0).toLocaleString("fr-FR")}`,
    otsu: "seuil automatique",
  }[method];
  return `${diameter === null ? "Diamètre non réglé" : `Cellules de ${diameter} pixels`}, ${threshold}`;
}

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: project, error, reload, setData, setError } = useResource<Project>(`projects/${id}`);
  const [uploads, setUploads] = useState(0);
  const job = project?.job;
  const running = job?.status === "queued" || job?.status === "running";

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void reload(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
      await reload();
    } catch (e) {
      setError(messageOf(e));
    }
  }

  if (!project) {
    return (
      <>
        <Header />
        <main className="mx-auto max-w-6xl p-6">{error ? <Notice tone="error">{error}</Notice> : <Loading />}</main>
      </>
    );
  }

  const analyse = (pairIds: string[] | null) =>
    act(() => api(`projects/${id}/jobs`, { method: "POST", json: { pair_ids: pairIds } }));
  const changeParams = async (change: Partial<Params>) => {
    const params = { ...project.params, ...change };
    setData({ ...project, params });
    try {
      setData(await api<Project>(`projects/${id}`, { method: "PATCH", json: { params } }));
    } catch (e) {
      setData(project);
      setError(messageOf(e));
    }
  };
  const todo = project.pairs.filter((p) => p.total === null || p.stale).length;
  const hasPairs = project.pairs.length > 0;

  return (
    <>
      <Header>
        <Link href="/" className="hover:text-ink">
          Vos projets
        </Link>
        {project.parent && (
          <>
            {" / "}
            <Link href={`/projets/${project.parent.id}`} className="hover:text-ink">
              {project.parent.name}
            </Link>
          </>
        )}
      </Header>
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <h1 className="min-w-0 text-2xl font-semibold tracking-tight break-words">{project.name}</h1>
          <div className="flex flex-wrap gap-2">
            {!project.parent && <AddSubProject parentId={id} />}
            <EditProject project={project} onSaved={reload} />
          </div>
        </div>
        {error && <Notice tone="error">{error}</Notice>}

        {project.children.length > 0 && <SubProjects project={project} showDownloads={!hasPairs} />}
        <Upload projectId={id} compact={hasPairs || uploads > 0 || project.children.length > 0} onUploaded={() => setUploads((n) => n + 1)} />
        <Pairing projectId={id} version={uploads} conditions={project.conditions.map((c) => c.name)} onCreated={() => void reload()} />

        {hasPairs && (
          <>
            {/* Se replie quand tout est analysé, pour montrer les résultats d'abord. */}
            <details className="card" open={todo > 0 && !running}>
              <summary className="px-5 py-4 sm:px-6">
                <h2 className="inline text-lg font-semibold">Réglages</h2>
                <span className="ml-3 text-sm text-soft">{describe(project.params)}</span>
              </summary>
              <div className="px-5 pt-2 pb-6 sm:px-6">
                <Settings params={project.params} sample={project.pairs[0]} disabled={running} onChange={(c) => void changeParams(c)} />
              </div>
            </details>

            <section className="space-y-4" aria-labelledby="results-title">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <h2 id="results-title" className="text-lg font-semibold">
                  Résultats
                </h2>
                {!running && (
                  <div className="flex flex-wrap items-center gap-4">
                    {project.params.diameter === null && todo > 0 && (
                      <p className="text-sm text-amber">Réglez d’abord le diamètre des cellules.</p>
                    )}
                    <Downloads project={project} />
                    <button type="button" className="btn-primary" disabled={todo === 0} onClick={() => void analyse(null)}>
                      {todo === 0 ? "Tout est analysé" : `Analyser ${plural(todo, "paire", "paires")}`}
                    </button>
                  </div>
                )}
              </div>
              {running && job && (
                <div className="card space-y-3 p-5" data-testid="job">
                  <div className="flex items-center justify-between gap-4 text-sm">
                    <p>{job.status === "queued" ? "En attente de démarrage" : job.message || "Analyse en cours"}</p>
                    <button
                      type="button"
                      className="btn-quiet"
                      onClick={() => void act(() => api(`jobs/${job.id}/cancel`, { method: "POST" }))}
                    >
                      Arrêter
                    </button>
                  </div>
                  <Progress value={job.progress} label="Avancement de l’analyse" />
                  <p className="text-sm text-soft">
                    Comptez environ une minute par paire. Vous pouvez fermer cette page, l’analyse continue.
                  </p>
                </div>
              )}
              {job?.status === "failed" && <Notice tone="error">{job.message}</Notice>}
              {project.warnings.map((w) => (
                <Notice key={w} tone="warning">
                  {w}
                </Notice>
              ))}
              <Results
                project={project}
                busy={running}
                onAnalyse={(pairId) => void analyse([pairId])}
                onChanged={reload}
                onDelete={(pairId) => void act(() => api(`pairs/${pairId}`, { method: "DELETE" }))}
              />
            </section>
          </>
        )}

        <div className="-mx-4 border-t border-line pt-4 sm:mx-0 [&>button]:sm:-ml-4">
          <Confirm
            trigger="Supprimer définitivement le projet"
            title={`Supprimer « ${project.name} » ?`}
            action="Tout supprimer"
            disabled={running}
            onConfirm={() =>
              void api(`projects/${id}`, { method: "DELETE" })
                .then(() => router.push(project.parent ? `/projets/${project.parent.id}` : "/"))
                .catch((e: unknown) => setError(messageOf(e)))
            }
          >
            {project.children.length > 0 &&
              `Ce projet contient ${plural(project.children.length, "sous-projet, effacé", "sous-projets, effacés")} avec lui. `}
            Toutes les images, les résultats et les corrections seront effacés du serveur. Aucune copie n’est gardée : c’est
            irréversible.
          </Confirm>
        </div>
      </main>
    </>
  );
}
