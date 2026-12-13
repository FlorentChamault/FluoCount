"use client";

import { type FormEvent, type ReactNode, useState } from "react";

import { messageOf } from "@/lib/api";

import { Notice } from "./ui";

const MIN_PASSWORD = 10;

export function AuthPage({ title, intro, children }: { title: string; intro: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-4 py-10">
      <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
      <div className="mt-2 space-y-2 text-soft">{intro}</div>
      <div className="mt-8">{children}</div>
    </main>
  );
}

/** Formulaire dont les champs sont lus à l'envoi ; `onSubmit` lance une erreur si le serveur refuse. */
export function SimpleForm({ action, children, onSubmit }: {
  action: string;
  children: ReactNode;
  onSubmit: (value: (name: string) => string, form: HTMLFormElement) => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const value = (name: string) => String(data.get(name) ?? "");
    if (data.has("confirmation") && value("confirmation") !== value("password")) {
      setError("Les deux mots de passe sont différents.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(value, form);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit} className="space-y-4">
      {children}
      {error && <Notice tone="error">{error}</Notice>}
      <button className="btn-primary w-full" disabled={busy}>
        {action}
      </button>
    </form>
  );
}

export function TextField({ label, hint, ...input }: { label: string; hint?: string } & React.ComponentProps<"input">) {
  return (
    <label className="block text-sm font-medium">
      {label}
      <input required className="field mt-1" {...input} />
      {hint && <span className="mt-1 block font-normal text-soft">{hint}</span>}
    </label>
  );
}

export function NewPassword({ label = "Mot de passe" }: { label?: string }) {
  const shared = { type: "password", autoComplete: "new-password", minLength: MIN_PASSWORD, maxLength: 200 };
  return (
    <>
      <TextField label={label} name="password" hint={`${MIN_PASSWORD} caractères au moins.`} {...shared} />
      <TextField label="Le même, une seconde fois" name="confirmation" {...shared} />
    </>
  );
}
