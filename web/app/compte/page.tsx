"use client";

import { useState } from "react";

import { NewPassword, SimpleForm, TextField } from "@/components/AccountForm";
import { Header, Loading, Notice } from "@/components/ui";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";
import { useResource } from "@/lib/useResource";

export default function AccountPage() {
  const { data: me, setData } = useResource<Me>("auth/me");
  const [done, setDone] = useState<string | null>(null);
  if (!me) return <Loading />;

  const save = (message: string) => async (value: (name: string) => string, form: HTMLFormElement) => {
    setDone(null);
    const json = {
      current_password: value("current"),
      ...(value("email") && { email: value("email") }),
      ...(value("password") && { password: value("password") }),
    };
    setData(await api<Me>("auth/me", { method: "PATCH", json }));
    form.reset();
    setDone(`${message} Vos autres appareils ont été déconnectés.`);
  };
  const current = <TextField label="Mot de passe actuel" name="current" type="password" autoComplete="current-password" />;

  return (
    <>
      <Header />
      <main className="mx-auto max-w-4xl space-y-6 px-4 py-8 sm:px-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Mon compte</h1>
          <p className="mt-1 text-sm wrap-anywhere text-soft">
            {me.email}
            {me.is_admin && ", administrateur"}
          </p>
        </div>
        {done && <Notice tone="info">{done}</Notice>}
        <div className="grid items-start gap-6 md:grid-cols-2">
          <section className="card p-5 sm:p-6">
            <h2 className="mb-4 text-lg font-semibold">Changer de mot de passe</h2>
            <SimpleForm action="Changer le mot de passe" onSubmit={save("Mot de passe changé.")}>
              {current}
              <NewPassword label="Nouveau mot de passe" />
            </SimpleForm>
          </section>
          <section className="card p-5 sm:p-6">
            <h2 className="mb-4 text-lg font-semibold">Changer d’adresse</h2>
            <SimpleForm action="Changer l’adresse" onSubmit={save("Adresse changée.")}>
              <TextField label="Nouvelle adresse e-mail" name="email" type="email" autoComplete="email" />
              {current}
            </SimpleForm>
          </section>
        </div>
      </main>
    </>
  );
}
