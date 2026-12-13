import type { Page } from "@playwright/test";

/** Compte administrateur créé par le test d'installation, sur la pile jetable de scripts/e2e.sh. */
export const ADMIN = { email: "marie@exemple.fr", password: "mot-de-passe-marie" };

export async function login(page: Page, { email, password } = ADMIN) {
  await page.goto("/connexion");
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
}
