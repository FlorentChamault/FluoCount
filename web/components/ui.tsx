"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { api } from "@/lib/api";
import type { Me } from "@/lib/types";
import { useResource } from "@/lib/useResource";

export function Header({ children }: { children?: ReactNode }) {
  const router = useRouter();
  const { data: me } = useResource<Me>("auth/me");
  const link = "inline-flex min-h-10 items-center text-sm text-soft hover:text-ink";
  return (
    <header className="border-b border-line bg-card">
      <div className="mx-auto flex min-h-14 max-w-6xl flex-wrap items-center gap-x-6 gap-y-1 px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2 font-semibold">
          <svg viewBox="0 0 20 20" className="size-5" aria-hidden="true">
            <circle cx="7" cy="8" r="5" fill="var(--color-leaf)" />
            <circle cx="15" cy="14" r="4" fill="none" stroke="var(--color-soft)" strokeWidth="1.5" />
          </svg>
          FluoCount
        </Link>
        {/* Sur téléphone, le chemin passe sous le menu. */}
        <div className="min-w-0 flex-1 text-sm text-soft max-sm:order-last max-sm:basis-full max-sm:not-empty:pb-3">{children}</div>
        {me?.is_admin && (
          <Link href="/utilisateurs" className={link}>
            Utilisateurs
          </Link>
        )}
        {me && (
          <Link href="/compte" className={link} title={me.email}>
            Mon compte
          </Link>
        )}
        <button
          type="button"
          className={link}
          onClick={async () => {
            await api("auth/logout", { method: "POST" }).catch(() => undefined);
            router.push("/connexion");
          }}
        >
          Se déconnecter
        </button>
      </div>
    </header>
  );
}

export function Notice({ tone, children }: { tone: "error" | "warning" | "info"; children: ReactNode }) {
  const colors = { error: "bg-blush text-brick", warning: "bg-honey text-amber", info: "bg-mint text-leaf-dark" };
  return (
    <div role={tone === "error" ? "alert" : "status"} className={`rounded-lg px-4 py-3 text-sm ${colors[tone]}`}>
      {children}
    </div>
  );
}

export function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-valuenow={Math.round(value)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
      className="h-2 overflow-hidden rounded-full bg-line"
    >
      <div className="h-full rounded-full bg-leaf transition-[width] duration-500" style={{ width: `${Math.max(2, value)}%` }} />
    </div>
  );
}

export const Loading = () => <p className="p-8 text-center text-sm text-soft">Chargement…</p>;
