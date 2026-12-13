const number = (digits: number) =>
  new Intl.NumberFormat("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const one = number(1);
const zero = number(0);

export const pct = (value: number | null) => (value === null ? "–" : `${one.format(value)} %`);
export const dec = (value: number) => one.format(value);
export const meanPct = ({ mean_pct: mean, sd_pct: sd }: { mean_pct: number | null; sd_pct: number | null }) =>
  mean !== null && sd !== null ? `${dec(mean)} ± ${dec(sd)} %` : pct(mean);
export const int = (value: number | null) => (value === null ? "–" : zero.format(value));
export const plural = (n: number, one_: string, many: string) => `${int(n)} ${n > 1 ? many : one_}`;
export const size = (bytes: number) =>
  bytes >= 2 ** 30 ? `${one.format(bytes / 2 ** 30)} Go` : `${one.format(bytes / 2 ** 20)} Mo`;
export const date = (iso: string) => new Intl.DateTimeFormat("fr-FR", { dateStyle: "long" }).format(new Date(iso));
