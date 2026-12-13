import { api, ApiError } from "./api";
import type { ImageFile } from "./types";

const CHUNK = 2 * 2 ** 20;
const RETRIES = 6;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Envoi par morceaux. Après une coupure, on repart de l'octet que le serveur a déjà reçu. */
export async function uploadFile(projectId: string, file: File, onProgress: (ratio: number) => void): Promise<void> {
  const target = await api<ImageFile>(`projects/${projectId}/files`, {
    method: "POST",
    json: { name: file.name, size: file.size },
  });
  const chunk = Math.min(CHUNK, target.chunk_size);
  let offset = target.status === "ready" ? file.size : target.received;
  let failures = 0;
  onProgress(offset / file.size);
  while (offset < file.size) {
    try {
      const state = await api<ImageFile>(`files/${target.id}/content?offset=${offset}`, {
        method: "PUT",
        body: file.slice(offset, offset + chunk),
      });
      offset = state.received;
      failures = 0;
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.status === 409) {
        offset = (error.detail as { received: number }).received;
      } else if ((error.status === 0 || error.status >= 500) && ++failures < RETRIES) {
        await wait(1000 * 2 ** failures);
      } else {
        throw error;
      }
    }
    onProgress(offset / file.size);
  }
}
