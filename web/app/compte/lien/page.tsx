"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AuthPage, NewPassword, SimpleForm } from "@/components/AccountForm";
import { Loading, Notice } from "@/components/ui";
import { api, messageOf } from "@/lib/api";

/** Le jeton est après « # » : le navigateur ne l'envoie pas, il n'apparaît donc dans aucun journal. */
export default function LinkPage() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [account, setAccount] = useState<{ email: string; first_time: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const found = window.location.hash.slice(1);
    setToken(found);
    api<{ email: string; first_time: boolean }>("auth/link/check", { method: "POST", json: { token: found } })
      .then(setAccount)
      .catch((e: unknown) => setError(messageOf(e)));
  }, []);

  if (error) {
    return (
      <AuthPage title="Lien inutilisable" intro={null}>
        <Notice tone="error">{error}</Notice>
      </AuthPage>
    );
  }
  if (!account) return <Loading />;
  return (
    <AuthPage
      title={account.first_time ? "Bienvenue dans FluoCount" : "Nouveau mot de passe"}
      intro={
        <p>
          Choisissez le mot de passe du compte <strong className="wrap-anywhere text-ink">{account.email}</strong>.
        </p>
      }
    >
      <SimpleForm
        action="Enregistrer et me connecter"
        onSubmit={async (value) => {
          await api("auth/link", { method: "POST", json: { token, password: value("password") } });
          router.replace("/");
        }}
      >
        <input type="email" name="email" autoComplete="username" defaultValue={account.email} hidden readOnly />
        <NewPassword />
      </SimpleForm>
    </AuthPage>
  );
}
