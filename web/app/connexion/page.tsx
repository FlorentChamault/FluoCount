"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { AuthPage, SimpleForm, TextField } from "@/components/AccountForm";
import { api, goTo } from "@/lib/api";
import { useResource } from "@/lib/useResource";

export default function LoginPage() {
  const router = useRouter();
  const { data: setup } = useResource<{ needed: boolean }>("auth/setup");
  useEffect(() => {
    if (setup?.needed) goTo("/installation");
  }, [setup]);

  return (
    <AuthPage title="FluoCount" intro={<p>Comptez les cellules fluorescentes de vos images de microscopie.</p>}>
      <SimpleForm
        action="Se connecter"
        onSubmit={async (value) => {
          await api("auth/login", { method: "POST", json: { email: value("email"), password: value("password") } });
          router.push("/");
        }}
      >
        <TextField label="Adresse e-mail" name="email" type="email" autoComplete="username" />
        <TextField label="Mot de passe" name="password" type="password" autoComplete="current-password" />
      </SimpleForm>
      <p className="mt-6 text-sm text-soft">
        Mot de passe oublié ? Demandez un nouveau lien à l’administrateur de votre installation.
      </p>
    </AuthPage>
  );
}
