import { expect, test } from "@playwright/test";

import { ADMIN, login } from "./compte";

const PAUL = { email: "paul@exemple.fr", password: "mot-de-passe-paul" };
const projects = { name: "Vos projets" };

test("premier lancement : création du compte administrateur", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Bienvenue dans FluoCount" })).toBeVisible();
  await page.getByLabel("Code d’installation").fill("FAUX-CODE");
  await page.getByLabel("Adresse e-mail").fill(ADMIN.email);
  await page.getByLabel("Mot de passe", { exact: false }).first().fill(ADMIN.password);
  await page.getByLabel("Le même, une seconde fois").fill("autre-chose-123");
  await page.getByRole("button", { name: "Créer le compte" }).click();
  await expect(page.getByText("Les deux mots de passe sont différents.")).toBeVisible();
  await page.getByLabel("Le même, une seconde fois").fill(ADMIN.password);
  await page.getByRole("button", { name: "Créer le compte" }).click();
  await expect(page.getByText("Ce code d'installation n'est pas le bon.")).toBeVisible();
  await page.getByLabel("Code d’installation").fill(process.env.SETUP_CODE ?? "");
  await page.getByRole("button", { name: "Créer le compte" }).click();
  await expect(page.getByRole("heading", projects)).toBeVisible();
  // L'installation est close.
  await page.goto("/installation");
  await expect(page).toHaveURL(/connexion/);
});

test("invitation, désactivation, suppression", async ({ page, browser, baseURL }) => {
  await login(page);
  await page.getByRole("link", { name: "Utilisateurs" }).click();
  await page.getByLabel("Adresse e-mail").fill(PAUL.email);
  await page.getByRole("button", { name: "Créer l’invitation" }).click();
  const link = await page.getByLabel("Lien à transmettre").inputValue();
  expect(link).toContain(`${baseURL}/compte/lien#`);
  const row = page.getByTestId("account").filter({ hasText: PAUL.email });
  await expect(row).toContainText("Invitation en attente");

  const context = await browser.newContext({ baseURL, locale: "fr-FR" });
  const paul = await context.newPage();
  await paul.goto(link);
  await expect(paul.getByText(PAUL.email)).toBeVisible();
  await paul.getByLabel("Mot de passe").fill(PAUL.password);
  await paul.getByLabel("Le même, une seconde fois").fill(PAUL.password);
  await paul.getByRole("button", { name: "Enregistrer et me connecter" }).click();
  await expect(paul.getByRole("heading", projects)).toBeVisible();
  await expect(paul.getByRole("link", { name: "Mon compte" })).toBeVisible();
  await expect(paul.getByRole("link", { name: "Utilisateurs" })).toHaveCount(0);

  // Changer son propre mot de passe.
  await paul.getByRole("link", { name: "Mon compte" }).click();
  const form = paul.locator("section").filter({ hasText: "Changer de mot de passe" });
  await form.getByLabel("Mot de passe actuel").fill(PAUL.password);
  await form.getByLabel("Nouveau mot de passe").fill("encore-un-autre-mot");
  await form.getByLabel("Le même, une seconde fois").fill("encore-un-autre-mot");
  await form.getByRole("button").click();
  await expect(paul.getByText("Mot de passe changé.")).toBeVisible();

  await page.reload();
  await expect(row).toContainText("Actif");
  await row.getByRole("button", { name: "Désactiver" }).click();
  await expect(row).toContainText("Désactivé");
  await paul.goto("/");
  await expect(paul).toHaveURL(/connexion/);
  await row.getByRole("button", { name: `Supprimer ${PAUL.email}` }).click();
  await page.getByRole("button", { name: "Supprimer le compte" }).click();
  await expect(row).toHaveCount(0);
  await context.close();
});
