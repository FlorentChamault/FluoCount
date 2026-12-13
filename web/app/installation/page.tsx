"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { AuthPage, NewPassword, SimpleForm, TextField } from "@/components/AccountForm";
import { api, goTo } from "@/lib/api";
import { useResource } from "@/lib/useResource";

export default function SetupPage() {
  const router = useRouter();
  const { data: setup } = useResource<{ needed: boolean }>("auth/setup");
  useEffect(() => {
    if (setup && !setup.needed) goTo("/connexion");
  }, [setup]);

  return (
    <AuthPage
      title="Bienvenue dans FluoCount"
      intro={<p>Créez le premier compte. Il sera administrateur : il pourra inviter les autres utilisateurs.</p>}
    >
      <SimpleForm
        action="Créer le compte"
        onSubmit={async (value) => {
          await api("auth/setup", {
            method: "POST",
            json: { code: value("code"), email: value("email"), password: value("password") },
          });
          router.push("/");
        }}
      >
        <div>
          <TextField label="Code d’installation" name="code" autoComplete="off" placeholder="XXXX-XXXX" maxLength={20} />
          <p className="mt-1 text-sm text-soft">
            Il prouve que vous avez accès au serveur. Pour l’afficher, lancez dans le dossier de FluoCount :
          </p>
          <code className="mt-2 block overflow-x-auto rounded-lg bg-night px-3 py-2 text-sm whitespace-nowrap text-white">
            docker compose logs api
          </code>
        </div>
        <TextField label="Adresse e-mail" name="email" type="email" autoComplete="username" />
        <NewPassword />
      </SimpleForm>
    </AuthPage>
  );
}
