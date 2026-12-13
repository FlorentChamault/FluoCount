"use client";

import { type PointerEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api } from "@/lib/api";
import { stateOf } from "@/lib/classify";
import { dec, int } from "@/lib/format";
import type { Cell, Contour, Kind, PairDetail } from "@/lib/types";

export type Mode = "gris" | "fluo" | "superposition";
export type Contrast = Record<Kind, [number, number]>;

interface View {
  scale: number;
  x: number;
  y: number;
}

interface Props {
  pair: PairDetail;
  mode: Mode;
  opacity: number;
  contours: boolean;
  contrast: Contrast;
  threshold: number | null;
  /** Diamètre de la cellule à ajouter, en pixels ; null si l'outil d'ajout est rangé. */
  adding: number | null;
  onCell: (cell: Cell) => void;
  onAdd: (point: { x: number; y: number }) => void;
}

const CLICK_PX = 4;
const COLORS = { pos: "#3cff3c", neg: "#ff5a4f", deleted: "#a3aaa7", excluded: "#a3aaa7", none: "#f5d76e", spot: "#ffd24a" };

function toPath(contour: Contour): Path2D {
  const path = new Path2D();
  contour.forEach(([x, y], i) => (i === 0 ? path.moveTo(x + 0.5, y + 0.5) : path.lineTo(x + 0.5, y + 0.5)));
  path.closePath();
  return path;
}

export const pendingSpots = (pair: PairDetail): Contour[] =>
  pair.green_spots.filter((spot) => {
    const xs = spot.map(([x]) => x);
    const ys = spot.map(([, y]) => y);
    return !pair.cells.some(
      ({ centroid_x: x, centroid_y: y }) =>
        x >= Math.min(...xs) && x <= Math.max(...xs) && y >= Math.min(...ys) && y <= Math.max(...ys),
    );
  });

function useImage(url: string): HTMLImageElement | null {
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    let current = true;
    const loading = new Image();
    loading.onload = () => current && setImage(loading); // l'ancienne reste affichée jusque-là
    loading.src = url;
    return () => {
      current = false;
    };
  }, [url]);
  return image;
}

export function Viewer({ pair, mode, opacity, contours, contrast, threshold, adding, onCell, onAdd }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [view, setView] = useState<View | null>(null);
  const [cursor, setCursor] = useState<{ x: number; y: number } | null>(null);
  const [raw, setRaw] = useState<{ gris: number; fluo: number | null } | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const travelled = useRef(0);

  const url = (kind: Kind) => `/api/pairs/${pair.id}/image/${kind}?lo=${contrast[kind][0]}&hi=${contrast[kind][1]}`;
  const gris = useImage(url("gris"));
  const fluo = useImage(url("fluo"));
  const shapes = useMemo(() => pair.cells.map((cell) => ({ cell, path: toPath(cell.contour) })), [pair.cells]);
  const excluded = useMemo(() => pair.excluded_contours.map(toPath), [pair.excluded_contours]);

  // Une tache verte disparaît des propositions dès qu'une cellule l'occupe.
  const spots = useMemo(() => pendingSpots(pair).map(toPath), [pair]);

  const fitted = useMemo<View>(() => {
    const scale = Math.min(size.width / pair.width, size.height / pair.height) || 1;
    return { scale, x: (size.width - pair.width * scale) / 2, y: (size.height - pair.height * scale) / 2 };
  }, [size, pair.width, pair.height]);
  const shown = view ?? fitted;

  const zoom = useCallback(
    (factor: number, at?: { x: number; y: number }) =>
      setView((current) => {
        const from = current ?? fitted;
        const scale = Math.min(40, Math.max(fitted.scale * 0.5, from.scale * factor));
        const center = at ?? { x: size.width / 2, y: size.height / 2 };
        const ratio = scale / from.scale;
        return { scale, x: center.x - (center.x - from.x) * ratio, y: center.y - (center.y - from.y) * ratio };
      }),
    [fitted, size],
  );
  const pan = (dx: number, dy: number) =>
    setView((current) => {
      const from = current ?? fitted;
      return { ...from, x: from.x + dx, y: from.y + dy };
    });

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault(); // impossible avec onWheel, que React déclare passif
      const box = element.getBoundingClientRect();
      zoom(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), { x: e.clientX - box.left, y: e.clientY - box.top });
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, [zoom]);

  const { scale, x: left, y: top } = shown;
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context || size.width === 0) return;
    const frame = requestAnimationFrame(() => {
      const ratio = window.devicePixelRatio || 1;
      const width = Math.round(size.width * ratio);
      const height = Math.round(size.height * ratio);
      if (element.width !== width || element.height !== height) Object.assign(element, { width, height });
      context.setTransform(1, 0, 0, 1, 0, 0);
      context.clearRect(0, 0, width, height);
      context.setTransform(ratio * scale, 0, 0, ratio * scale, ratio * left, ratio * top);
      context.imageSmoothingEnabled = scale < 2;
      context.imageSmoothingQuality = "high";
      if (mode !== "fluo" && gris) context.drawImage(gris, 0, 0, pair.width, pair.height);
      if (mode !== "gris" && fluo) {
        context.globalCompositeOperation = "lighter";
        context.globalAlpha = mode === "fluo" ? 1 : opacity;
        const { dx, dy } = pair.shift ?? { dx: 0, dy: 0 };
        context.drawImage(fluo, -dx, -dy, pair.width, pair.height);
        context.globalCompositeOperation = "source-over";
        context.globalAlpha = 1;
      }
      if (!contours) return;
      const stroke = (path: Path2D, color: string, dashed: boolean, strong = false) => {
        context.setLineDash(dashed ? [4 / scale, 4 / scale] : []);
        context.lineWidth = (strong ? 3 : 1.75) / scale;
        context.strokeStyle = color;
        context.stroke(path);
      };
      for (const path of excluded) stroke(path, COLORS.excluded, true);
      for (const path of spots) stroke(path, COLORS.spot, true, true);
      // Les positives en dernier : leur contour reste visible contre une voisine négative.
      const drawn = shapes.map((shape) => ({ ...shape, state: stateOf(shape.cell, threshold) }));
      drawn.sort((a, b) => Number(a.state === "pos") - Number(b.state === "pos"));
      for (const { cell, path, state } of drawn) {
        stroke(path, COLORS[state ?? "none"], state === "deleted", (cell.manual_state !== null || cell.added) && state !== "deleted");
      }
      if (adding !== null && cursor) {
        const circle = new Path2D();
        circle.arc(cursor.x, cursor.y, adding / 2, 0, 2 * Math.PI);
        stroke(circle, COLORS.spot, false);
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [size, scale, left, top, mode, opacity, contours, gris, fluo, shapes, excluded, spots, threshold, pair, adding, cursor]);

  const pixelX = cursor ? Math.floor(cursor.x) : null;
  const pixelY = cursor ? Math.floor(cursor.y) : null;
  useEffect(() => {
    if (pixelX === null || pixelY === null) return;
    let current = true;
    const timer = setTimeout(() => {
      api<{ gris: number; fluo: number | null }>(`pairs/${pair.id}/pixel?x=${pixelX}&y=${pixelY}`)
        .then((value) => current && setRaw(value))
        .catch(() => undefined);
    }, 60);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [pixelX, pixelY, pair.id]);

  const toImage = (e: PointerEvent) => {
    const box = e.currentTarget.getBoundingClientRect();
    return { x: (e.clientX - box.left - left) / scale, y: (e.clientY - box.top - top) / scale };
  };

  function isInside(path: Path2D, point: { x: number; y: number }): boolean {
    const context = canvas.current?.getContext("2d");
    if (!context) return false;
    context.save();
    context.setTransform(1, 0, 0, 1, 0, 0);
    const hit = context.isPointInPath(path, point.x, point.y);
    context.restore();
    return hit;
  }
  const cellAt = (point: { x: number; y: number }) => shapes.find(({ path }) => isInside(path, point))?.cell ?? null;
  const onSpot = (point: { x: number; y: number }) => spots.some((path) => isInside(path, point));

  function move(e: PointerEvent<HTMLCanvasElement>) {
    const before = pointers.current.get(e.pointerId);
    if (before) {
      const others = [...pointers.current].filter(([id]) => id !== e.pointerId).map(([, p]) => p);
      const now = { x: e.clientX, y: e.clientY };
      const other = others[0];
      travelled.current += Math.hypot(now.x - before.x, now.y - before.y);
      if (other) {
        const box = e.currentTarget.getBoundingClientRect();
        const distance = (p: { x: number; y: number }) => Math.hypot(p.x - other.x, p.y - other.y) || 1;
        zoom(distance(now) / distance(before), { x: (now.x + other.x) / 2 - box.left, y: (now.y + other.y) / 2 - box.top });
      } else if (travelled.current > CLICK_PX) {
        pan(now.x - before.x, now.y - before.y);
      }
      pointers.current.set(e.pointerId, now);
    }
    const point = toImage(e);
    const inside = point.x >= 0 && point.y >= 0 && point.x < pair.width && point.y < pair.height;
    setCursor(inside ? point : null);
    if (!inside) setRaw(null);
  }

  const hovered = cursor && contours ? cellAt(cursor) : null;
  const clickable = hovered !== null || (cursor !== null && contours && onSpot(cursor));
  return (
    <div className="relative size-full min-h-0 overflow-hidden">
      <canvas
        ref={canvas}
        tabIndex={0}
        role="img"
        aria-label={`${pair.name}. Flèches pour se déplacer, + et - pour zoomer, 0 pour tout voir.`}
        data-testid="viewer"
        data-scale={scale}
        data-left={left}
        data-top={top}
        data-ready={Boolean(gris && fluo)}
        className={`absolute inset-0 size-full touch-none ${
          clickable ? "cursor-pointer" : adding !== null ? "cursor-crosshair" : "cursor-grab active:cursor-grabbing"
        }`}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          if (pointers.current.size === 0) travelled.current = 0;
          pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        }}
        onPointerMove={move}
        onPointerUp={(e) => {
          const alone = pointers.current.size === 1;
          pointers.current.delete(e.pointerId);
          if (!alone || travelled.current > CLICK_PX || e.button !== 0 || !contours) return;
          const point = toImage(e);
          const cell = cellAt(point);
          const inImage = point.x >= 0 && point.y >= 0 && point.x < pair.width && point.y < pair.height;
          if (cell) onCell(cell);
          else if (onSpot(point) || (adding !== null && inImage)) onAdd(point);
        }}
        onPointerCancel={(e) => pointers.current.delete(e.pointerId)}
        onPointerLeave={() => {
          setCursor(null);
          setRaw(null);
        }}
        onKeyDown={(e) => {
          const step = 60;
          const actions: Record<string, () => void> = {
            ArrowLeft: () => pan(step, 0),
            ArrowRight: () => pan(-step, 0),
            ArrowUp: () => pan(0, step),
            ArrowDown: () => pan(0, -step),
            "+": () => zoom(1.4),
            "=": () => zoom(1.4),
            "-": () => zoom(1 / 1.4),
            "0": () => setView(null),
          };
          const action = actions[e.key];
          if (!action || e.ctrlKey || e.metaKey) return;
          e.preventDefault();
          action();
        }}
      />
      <div className="absolute right-3 bottom-3 flex overflow-hidden rounded-lg border border-night-line bg-night-2">
        {(
          [
            ["−", "Dézoomer", () => zoom(1 / 1.4)],
            ["+", "Zoomer", () => zoom(1.4)],
            ["Tout voir", "Voir toute l’image", () => setView(null)],
          ] as const
        ).map(([text, label, action]) => (
          <button key={label} type="button" aria-label={label} className="min-h-10 min-w-10 px-3 text-sm hover:bg-night-line" onClick={action}>
            {text}
          </button>
        ))}
      </div>
      {cursor && (
        <p
          data-testid="readout"
          className="pointer-events-none absolute bottom-3 left-3 rounded-lg bg-night-2/95 px-3 py-2 text-xs leading-relaxed tabular-nums"
        >
          x {pixelX}, y {pixelY}
          <br />
          Blanche {raw ? int(raw.gris) : "…"}, fluo {raw ? int(raw.fluo) : "…"}
          {hovered && (
            <>
              <br />
              Cette cellule : {int(hovered.core_fluo)}
              {pair.background ? `, soit ${dec(hovered.core_fluo / pair.background)} × le fond` : ""}
            </>
          )}
        </p>
      )}
    </div>
  );
}
