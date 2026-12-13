import { defineConfig } from "@playwright/test";

// À lancer par scripts/e2e.sh, sur une installation neuve : les tests se suivent dans l'ordre des fichiers.
export default defineConfig({
  testDir: "e2e",
  timeout: 6 * 60_000, // une vraie analyse sur processeur
  expect: { timeout: 15_000 },
  workers: 1,
  maxFailures: 1,
  use: {
    baseURL: process.env.BASE_URL ?? "http://127.0.0.1:8096",
    locale: "fr-FR",
    viewport: { width: 1360, height: 860 },
    screenshot: "only-on-failure",
  },
});
