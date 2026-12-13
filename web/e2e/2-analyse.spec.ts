import { readFile } from "node:fs/promises";

import { expect, type Locator, test } from "@playwright/test";

import { login } from "./compte";
import { CELL, syntheticPair } from "./synthetic";

/** Position à l'écran d'un point de l'image. */
async function at(viewer: Locator, point: { x: number; y: number }) {
  const number = async (name: string) => Number(await viewer.getAttribute(`data-${name}`));
  const scale = await number("scale");
  return { x: (await number("left")) + point.x * scale, y: (await number("top")) + point.y * scale };
}

test("une page protégée renvoie vers la connexion", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/connexion/);
});

test("de l'envoi des images au pourcentage corrigé", async ({ page, baseURL }) => {
  const outside: string[] = [];
  const problems: string[] = [];
  page.on("request", (r) => {
    const url = new URL(r.url());
    if (url.protocol.startsWith("http") && url.host !== new URL(baseURL ?? "").host) outside.push(r.url());
  });
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));

  await login(page);
  await expect(page.getByRole("heading", { name: "Vos projets" })).toBeVisible();
  const name = `Test automatique ${Date.now()}`;
  await page.getByLabel("Nom du nouveau projet").fill(name);
  await page.getByRole("button", { name: "Créer" }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();

  // Une image illisible est refusée avec une explication, sans bloquer les autres.
  await page.getByTestId("file-input").setInputFiles([
    ...syntheticPair("champ1"),
    { name: "abime.tif", mimeType: "image/tiff", buffer: Buffer.from("pas une image") },
  ]);
  await expect(page.getByTestId("pair-row")).toHaveCount(1);
  await expect(page.getByText("1 image n’a pas été ajoutée")).toBeVisible();
  await expect(page.getByLabel("Image Lumière blanche")).toHaveValue(/.+/);

  const validate = page.getByRole("button", { name: /^Valider/ });
  await expect(validate).toBeDisabled();
  await page.getByLabel("Condition", { exact: true }).fill("Traitées");
  await validate.click();

  await page.getByRole("button", { name: "Analyser 1 paire" }).click();
  await expect(page.getByTestId("job")).toBeVisible();
  const row = page.getByTestId("result-row");
  await expect(row).toContainText("44,4 %", { timeout: 5 * 60_000 });
  await expect(page.getByTestId("condition-row")).toContainText("Traitées");

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Exporter en Excel" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(new RegExp(`^${name} - FluoCount [\\d-]+\\.xlsx$`));
  expect((await readFile(await file.path())).subarray(0, 2).toString()).toBe("PK");

  // Correction à la main : positive → négative → supprimée → automatique.
  await row.getByRole("link").click();
  const viewer = page.getByTestId("viewer");
  await expect(viewer).toHaveAttribute("data-ready", "true");
  await expect(page.getByTestId("pct")).toHaveText("44,4 %");
  const position = await at(viewer, CELL.positive);
  await viewer.click({ position });
  await expect(page.getByTestId("pct")).toHaveText("33,3 %");
  await expect(page.getByTestId("corrections")).toHaveText("1 correction manuelle");
  await viewer.click({ position });
  await expect(page.getByTestId("pct")).toHaveText("37,5 %");
  await viewer.click({ position });
  await expect(page.getByTestId("pct")).toHaveText("44,4 %");
  await viewer.click({ position: await at(viewer, CELL.negative) });
  await expect(page.getByTestId("pct")).toHaveText("55,6 %");

  // Ajout d'une cellule manquée : négative, puis positive, puis retirée.
  await page.getByRole("button", { name: "Ajouter une cellule manquée" }).click();
  const empty = await at(viewer, { x: 89, y: 89 });
  await viewer.click({ position: empty });
  await expect(page.getByTestId("pct")).toHaveText("50,0 %");
  await expect(page.getByTestId("corrections")).toHaveText("2 corrections manuelles");
  await viewer.click({ position: empty });
  await expect(page.getByTestId("pct")).toHaveText("60,0 %");
  await viewer.click({ position: empty });
  await expect(page.getByTestId("pct")).toHaveText("55,6 %");
  await page.getByRole("button", { name: "Terminer les ajouts" }).click();

  // Zoom et valeur brute sous le curseur.
  const before = Number(await viewer.getAttribute("data-scale"));
  await page.getByRole("button", { name: "Zoomer", exact: true }).click();
  await expect.poll(async () => Number(await viewer.getAttribute("data-scale"))).toBeGreaterThan(before);
  await viewer.hover({ position: await at(viewer, CELL.positive) });
  await expect(page.getByTestId("readout")).toContainText(/fluo [12]\s\d{3}/);

  // Un seuil très bas rend toutes les cellules positives, et il est enregistré.
  const threshold = page.getByLabel("Seuil de positivité");
  await threshold.fill("1.1");
  await expect(page.getByTestId("pct")).toHaveText("100,0 %");
  await page.reload();
  await expect(page.getByTestId("pct")).toHaveText("100,0 %");
  await expect(page.getByTestId("corrections")).toHaveText("1 correction manuelle");

  // Modifier la paire, puis le projet.
  await page.getByRole("link", { name: `← ${name}` }).click();
  await row.getByRole("button", { name: /^Modifier/ }).click();
  await page.getByLabel("Nom de la paire").fill("Champ A");
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await expect(row).toContainText("Champ A");
  await page.getByRole("button", { name: "Modifier le projet" }).click();
  await page.getByLabel("Nom du projet").fill(`${name} bis`);
  await page.getByLabel("Condition 1").fill("Traitées 24 h");
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByRole("heading", { name: `${name} bis` })).toBeVisible();
  await expect(page.getByTestId("condition-row")).toContainText("Traitées 24 h");

  // Un projet principal, puis le projet rangé dedans : il devient un sous-projet.
  const main = `Principal ${Date.now()}`;
  await page.getByRole("link", { name: "Vos projets" }).click();
  await page.getByLabel("Nom du nouveau projet").fill(main);
  await page.getByRole("button", { name: "Créer" }).click();
  await page.getByRole("button", { name: "Ajouter un sous-projet" }).click();
  await page.getByLabel("Nom", { exact: true }).fill("Essai vide");
  await page.getByRole("button", { name: "Créer le sous-projet" }).click();
  await expect(page.getByRole("heading", { name: "Essai vide" })).toBeVisible();
  await page.getByRole("link", { name: "Vos projets" }).click();
  await page.getByRole("link", { name: `${name} bis` }).click();
  await page.getByRole("button", { name: "Modifier le projet" }).click();
  await page.getByLabel("Rangé dans").selectOption({ label: main });
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await page.getByRole("link", { name: main }).click();
  await expect(page.getByTestId("sub-project")).toHaveCount(2);
  await expect(page.getByTestId("sub-project").first()).toContainText("100,0 %");
  const images = page.waitForEvent("download");
  await page.getByRole("link", { name: "Télécharger les images annotées" }).click();
  const zip = await readFile(await (await images).path());
  expect(zip.includes(`${name} bis/Traitées 24 h/Champ A.png`)).toBe(true);

  // Suppression définitive, sous-projets compris.
  await page.getByRole("button", { name: "Supprimer définitivement le projet" }).click();
  await expect(page.getByText("Ce projet contient 2 sous-projets")).toBeVisible();
  await page.getByRole("button", { name: "Tout supprimer" }).click();
  await expect(page.getByRole("heading", { name: "Vos projets" })).toBeVisible();
  await expect(page.getByText(name)).toHaveCount(0);

  expect(outside).toEqual([]);
  expect(problems.filter((p) => !p.includes("422"))).toEqual([]);
});
