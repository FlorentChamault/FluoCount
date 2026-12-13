"use client";

import { useRef, useState } from "react";

import { SimpleForm, TextField } from "@/components/AccountForm";
import { Confirm } from "@/components/controls";
import { Header, Loading, Notice } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { date, plural, size } from "@/lib/format";
import type { Account, AccountLink, Me } from "@/lib/types";
import { useResource } from "@/lib/useResource";

const STATUS: Record<Account["status"], string> = {
  invited: "Invitation en attente",
  active: "Actif",
  disabled: "Désactivé",
};

export default function UsersPage() {
  const { data: me } = useResource<Me>("auth/me");
  const { data: accounts, error, reload, setError } = useResource<Account[]>("users");
  const [link, setLink] = useState<AccountLink | null>(null);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
      await reload();
    } catch (e) {
      setError(messageOf(e));
    }
  }
  const newLink = (account: Account) =>
    act(async () => setLink(await api<AccountLink>(`users/${account.id}/link`, { method: "POST" })));
  const change = (account: Account, json: { is_admin?: boolean; active?: boolean }) =>
    act(() => api(`users/${account.id}`, { method: "PATCH", json }));

  return (
    <>
      <Header />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Utilisateurs</h1>
          <p className="mt-1 max-w-prose text-sm text-soft">
            Chacun ne voit que ses propres projets. Un administrateur gère les comptes, sans accès aux images des autres.
          </p>
        </div>
        {error && <Notice tone="error">{error}</Notice>}
        {link && <LinkNotice key={link.token} link={link} onClose={() => setLink(null)} />}

        <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
          {accounts ? (
            <ul className="card divide-y divide-line">
              {accounts.map((account) => (
                <li key={account.id} className="px-5 py-4" data-testid="account">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                    <p className="min-w-0 font-medium wrap-anywhere">
                      {account.email}
                      {account.id === me?.id && <span className="font-normal text-soft"> (vous)</span>}
                    </p>
                    <p className={`text-sm ${account.status === "active" ? "text-leaf-dark" : "text-amber"}`}>
                      {STATUS[account.status]}
                    </p>
                  </div>
                  <p className="mt-1 text-sm text-soft tabular-nums">
                    {account.is_admin ? "Administrateur" : "Utilisateur"} depuis le {date(account.created_at)},{" "}
                    {account.n_projects === 0 ? "aucun projet" : `${plural(account.n_projects, "projet", "projets")}, ${size(account.used_bytes)}`}
                  </p>
                  {account.id !== me?.id && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {account.status !== "disabled" && (
                        <button type="button" className="btn-quiet" onClick={() => void newLink(account)}>
                          {account.status === "invited" ? "Nouveau lien d’invitation" : "Lien de nouveau mot de passe"}
                        </button>
                      )}
                      {account.status !== "disabled" && (
                        <button type="button" className="btn-quiet" onClick={() => void change(account, { is_admin: !account.is_admin })}>
                          {account.is_admin ? "Retirer l’administration" : "Nommer administrateur"}
                        </button>
                      )}
                      <button type="button" className="btn-quiet" onClick={() => void change(account, { active: account.status === "disabled" })}>
                        {account.status === "disabled" ? "Réactiver" : "Désactiver"}
                      </button>
                      <Confirm
                        trigger="Supprimer"
                        triggerLabel={`Supprimer ${account.email}`}
                        title={`Supprimer ${account.email} ?`}
                        action="Supprimer le compte"
                        onConfirm={() => void act(() => api(`users/${account.id}`, { method: "DELETE" }))}
                      >
                        {account.n_projects === 0
                          ? "Ce compte n’a aucun projet."
                          : `Ses ${plural(account.n_projects, "projet", "projets")}, avec toutes les images et tous les résultats, seront effacés du serveur.`}{" "}
                        C’est irréversible. Pour seulement bloquer l’accès, désactivez le compte.
                      </Confirm>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            !error && <Loading />
          )}

          <section className="card p-5">
            <h2 className="text-lg font-semibold">Inviter quelqu’un</h2>
            <p className="mt-1 mb-4 text-sm text-soft">
              Vous obtiendrez un lien à lui transmettre. Cette personne choisira elle-même son mot de passe.
            </p>
            <SimpleForm
              action="Créer l’invitation"
              onSubmit={async (value, form) => {
                setLink(await api<AccountLink>("users", { method: "POST", json: { email: value("email"), is_admin: value("admin") === "on" } }));
                form.reset();
                await reload();
              }}
            >
              <TextField label="Adresse e-mail" name="email" type="email" autoComplete="off" />
              <label className="flex min-h-10 items-center gap-3 text-sm">
                <input type="checkbox" name="admin" className="size-4 accent-leaf" />
                Administrateur
              </label>
            </SimpleForm>
          </section>
        </div>
      </main>
    </>
  );
}

function LinkNotice({ link, onClose }: { link: AccountLink; onClose: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  const url = `${window.location.origin}/compte/lien#${link.token}`;

  async function copy() {
    input.current?.select();
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      document.execCommand("copy"); // navigator.clipboard n'existe pas sans HTTPS
    }
    setCopied(true);
  }

  return (
    <section className="rounded-xl bg-mint p-5" aria-labelledby="link-title">
      <h2 id="link-title" className="font-semibold">
        Lien pour <span className="wrap-anywhere">{link.email}</span>
      </h2>
      <p className="mt-1 text-sm text-leaf-dark">
        Transmettez-le par un moyen sûr : il donne accès au compte. Il sert une seule fois, jusqu’au {date(link.expires_at)}, et
        ne sera plus affiché.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <input
          ref={input}
          readOnly
          aria-label="Lien à transmettre"
          className="field min-w-0 flex-1 basis-64"
          value={url}
          onFocus={(e) => e.target.select()}
        />
        <button type="button" className="btn-primary" onClick={() => void copy()}>
          {copied ? "Copié" : "Copier"}
        </button>
        <button type="button" className="btn-quiet" onClick={onClose}>
          Fermer
        </button>
      </div>
    </section>
  );
}
