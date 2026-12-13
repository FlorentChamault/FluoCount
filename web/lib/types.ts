export interface Me {
  id: string;
  email: string;
  is_admin: boolean;
}

export interface Account extends Me {
  status: "invited" | "active" | "disabled";
  created_at: string;
  n_projects: number;
  used_bytes: number;
}

export interface AccountLink {
  token: string;
  email: string;
  expires_at: string;
}

export type State = "pos" | "neg" | "deleted";
export type Kind = "gris" | "fluo";
export type Method = "ratio_fond" | "absolu" | "otsu";
export type Contour = [number, number][];

export interface Params {
  diameter: number | null;
  area_min: number | null;
  area_max: number | null;
  exclude_border: boolean;
  flow_threshold: number;
  cellprob_threshold: number;
  max_shift_px: number;
  pixel_um: number | null;
  method: Method;
  k: number;
  value: number | null;
}

export interface Warning {
  code: string;
  message: string;
}

export interface Job {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: number;
  message: string;
}

export interface Pair {
  id: string;
  name: string;
  condition_id: string;
  status: "new" | "queued" | "running" | "done" | "failed";
  error: string | null;
  stale: boolean;
  width: number;
  height: number;
  gris_file_id: string;
  fluo_file_id: string;
  background: number | null;
  total: number | null;
  positives: number | null;
  pct: number | null;
  threshold: number | null;
  otsu_threshold: number | null;
  corrections: number;
  warnings: Warning[];
}

export interface Condition {
  id: string;
  name: string;
  n_pairs: number;
  mean_pct: number | null;
  sd_pct: number | null;
  total: number;
  positives: number;
}

export interface SubProject {
  id: string;
  name: string;
  n_pairs: number;
  conditions: Condition[];
}

export interface Project {
  id: string;
  name: string;
  parent: { id: string; name: string } | null;
  children: SubProject[];
  params: Params;
  conditions: Condition[];
  pairs: Pair[];
  warnings: string[];
  job: Job | null;
}

export interface ProjectSummary {
  id: string;
  parent_id: string | null;
  name: string;
  created_at: string;
  n_pairs: number;
  n_done: number;
}

export interface ImageFile {
  id: string;
  name: string;
  size: number;
  received: number;
  chunk_size: number;
  status: "uploading" | "ready";
  role: Kind | "multi" | null;
  role_source: string | null;
  info: { n_channels?: number; channel_names?: (string | null)[]; scale_bar_px?: number | null; objective?: string | null };
}

export interface Proposal {
  name: string;
  gris_file_id: string;
  fluo_file_id: string;
  reason: string;
}

export interface Cell {
  label: number;
  centroid_x: number;
  centroid_y: number;
  area_px: number;
  area_um2: number | null;
  mean_fluo: number;
  core_fluo: number;
  contour: Contour;
  manual_state: State | null;
  added: boolean;
}

export interface PairDetail extends Pair {
  project_id: string;
  cells: Cell[];
  excluded_contours: Contour[];
  green_spots: Contour[];
  shift: { dy: number; dx: number; status: string } | null;
  contrast: Record<Kind, [number, number]>;
  ranges: Record<Kind, [number, number]>;
}
