export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail: unknown,
  ) {
    super(message);
  }
}

let leaving = false;

/** Change de page une seule fois, même si plusieurs requêtes échouent ensemble. */
export function goTo(path: string) {
  if (leaving) return;
  leaving = true;
  window.location.replace(path);
}

export async function api<T>(path: string, init: { method?: string; json?: unknown; body?: Blob } = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method: init.method ?? "GET",
      headers: init.json !== undefined ? { "Content-Type": "application/json" } : init.body ? { "Content-Type": "application/octet-stream" } : {},
      body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
    });
  } catch {
    throw new ApiError("Le serveur ne répond pas. Vérifiez votre connexion, puis réessayez.", 0, null);
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (response.ok) return data as T;
  if (response.status === 401 && path !== "auth/login") {
    goTo("/connexion");
  }
  const detail = (data as { detail?: unknown } | null)?.detail;
  throw new ApiError(
    typeof detail === "string" ? detail : `Une erreur est survenue (code ${response.status}). Réessayez.`,
    response.status,
    detail,
  );
}

export const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : "Une erreur inattendue est survenue.";
