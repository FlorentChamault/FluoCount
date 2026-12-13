"use client";

import { useId } from "react";

import { api } from "@/lib/api";
import type { Condition, Pair, Project, ProjectSummary } from "@/lib/types";
import { useResource } from "@/lib/useResource";

import { TextField } from "./AccountForm";
import { FormDialog } from "./controls";

export function EditProject({ project, onSaved }: { project: Project; onSaved: () => Promise<void> }) {
  return (
    <FormDialog
      trigger="Modifier le projet"
      title="Modifier le projet"
      action="Enregistrer"
      onSubmit={async (value) => {
        const parent = value("parent") || null;
        const conditions = Object.fromEntries(project.conditions.map(({ id }) => [id, value(id)]));
        await api(`projects/${project.id}`, { method: "PATCH", json: { name: value("name"), parent_id: parent, conditions } });
        await onSaved();
      }}
    >
      <TextField label="Nom du projet" name="name" defaultValue={project.name} maxLength={200} />
      <ParentField project={project} />
      {project.conditions.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Conditions</legend>
          {project.conditions.map((c, i) => (
            <input key={c.id} className="field" required maxLength={200} aria-label={`Condition ${i + 1}`} name={c.id} defaultValue={c.name} />
          ))}
          <p className="text-sm text-soft">Donner le même nom à deux conditions les réunit.</p>
        </fieldset>
      )}
    </FormDialog>
  );
}

function ParentField({ project }: { project: Project }) {
  const { data: projects } = useResource<ProjectSummary[]>("projects");
  if (project.children.length > 0) {
    return <p className="text-sm text-soft">Ce projet contient des sous-projets : il ne peut pas être rangé dans un autre.</p>;
  }
  const current = project.parent?.id ?? "";
  const others = projects?.filter((p) => p.parent_id === null && p.id !== project.id) ?? (project.parent ? [project.parent] : []);
  return (
    <label className="block text-sm font-medium">
      Rangé dans
      {/* La clé remet le bon choix quand la liste arrive. */}
      <select key={others.length} name="parent" className="field mt-1 font-normal" defaultValue={current}>
        <option value="">Aucun : c’est un projet principal</option>
        {others.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}

interface EditPairProps {
  pair: Pair;
  condition: string;
  conditions: Condition[];
  onSaved: () => Promise<void>;
}

export function EditPair({ pair, condition, conditions, onSaved }: EditPairProps) {
  const list = useId();
  return (
    <FormDialog
      trigger="Modifier"
      triggerLabel={`Modifier ${pair.name}`}
      className="min-h-10 px-2 text-leaf-dark hover:underline"
      title="Modifier la paire"
      action="Enregistrer"
      onSubmit={async (value) => {
        await api(`pairs/${pair.id}`, { method: "PATCH", json: { name: value("name"), condition: value("condition") } });
        await onSaved();
      }}
    >
      <TextField label="Nom de la paire" name="name" defaultValue={pair.name} maxLength={300} />
      <TextField label="Condition" name="condition" defaultValue={condition} maxLength={200} list={list} />
      <datalist id={list}>
        {conditions.map((c) => (
          <option key={c.id} value={c.name} />
        ))}
      </datalist>
    </FormDialog>
  );
}
