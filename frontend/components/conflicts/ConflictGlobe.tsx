"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  geoCentroid,
  geoContains,
  geoDistance,
  geoGraticule10,
  geoOrthographic,
  geoPath,
  type GeoPermissibleObjects,
  type GeoProjection,
} from "d3-geo";

import { focusCountries, type Conflict } from "@/lib/conflicts/data";
import { INTENSITY_SHORT, LAND, NEWS_BLUE, intensityColor } from "@/lib/conflicts/labels";
import { cachedWorld, loadWorld, type Country, type World } from "@/lib/kaart/world";

/** A country smaller than this on screen (px²) gets a dot in its colour, so it can be seen */
const SMALL_AREA = 70;
const TAP_SLOP = 6;
const START: [number, number] = [-34, -14];

interface Dot {
  x: number;
  y: number;
  r: number;
  conflict: Conflict;
}

interface Scene {
  projection: GeoProjection;
  dots: Dot[];
}

function weight(conflict: Conflict): number {
  return conflict.intensity ?? 9;
}

/** Of the conflicts in one country, the heaviest gives its colour. */
function heaviest(list: Conflict[]): Conflict {
  return [...list].sort((a, b) => weight(a) - weight(b) || b.count - a.count)[0];
}

function centreOf(conflict: Conflict, world: World): [number, number] | null {
  const points = focusCountries(conflict)
    .map((iso) => world.byIso.get(iso))
    .filter((country): country is Country => Boolean(country))
    .map((country) => geoCentroid(country as GeoPermissibleObjects));
  if (!points.length) return null;
  return [points.reduce((sum, p) => sum + p[0], 0) / points.length, points.reduce((sum, p) => sum + p[1], 0) / points.length];
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/**
 * The world with every conflict: a country in the colour of its heaviest conflict (deaths a year),
 * a blue dot for our news about it (bigger = more). Drag to turn (a finger only sideways, up and
 * down scrolls the page), tap a dot or a country to open its conflict, a mouse shows a tooltip.
 * `focus`: a small globe turned to one conflict, only its countries coloured and outlined.
 */
export function ConflictGlobe({
  conflicts,
  kind = null,
  focus = null,
  onOpen,
  className = "",
  label,
}: {
  conflicts: Conflict[];
  kind?: string | null;
  focus?: Conflict | null;
  onOpen?: (id: string) => void;
  className?: string;
  label: string;
}) {
  const wrapper = useRef<HTMLDivElement | null>(null);
  const canvas = useRef<HTMLCanvasElement | null>(null);
  const [world, setWorld] = useState<World | null>(cachedWorld());
  const [size, setSize] = useState(0);
  const rotation = useRef<[number, number]>(START);
  const scene = useRef<Scene | null>(null);
  const drag = useRef<{ x: number; y: number; start: [number, number]; moved: boolean; id: number } | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; lines: Conflict[] } | null>(null);

  useEffect(() => {
    let alive = true;
    loadWorld().then((loaded) => {
      if (alive) setWorld(loaded);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const element = wrapper.current;
    if (!element) return;
    const measure = () => setSize(Math.round(element.clientWidth));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const shown = useMemo(() => (kind ? conflicts.filter((conflict) => conflict.kind === kind) : conflicts), [conflicts, kind]);
  const byIso = useMemo(() => {
    const out = new Map<string, Conflict[]>();
    for (const conflict of focus ? [focus] : shown) {
      for (const iso of conflict.countries) out.set(iso, [...(out.get(iso) ?? []), conflict]);
    }
    return out;
  }, [shown, focus]);
  const maxCount = useMemo(() => Math.max(1, ...conflicts.map((conflict) => conflict.count)), [conflicts]);

  const draw = useCallback(() => {
    const element = canvas.current;
    if (!element || !size) return;
    const ratio = typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;
    const pixels = Math.round(size * ratio);
    // Width AND height: a globe of 150 px on a screen of density 2 is 300 wide, the default width of
    // a canvas, while its default height (150) would stretch it
    if (element.width !== pixels || element.height !== pixels) {
      element.width = pixels;
      element.height = pixels;
    }
    const context = element.getContext("2d");
    if (!context) return;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, size, size);
    // The small globe looks at its conflict
    if (focus && world) {
      const point = centreOf(focus, world) ?? [20, 10];
      rotation.current = [-point[0], Math.max(-60, Math.min(60, -point[1]))];
    }
    const projection = geoOrthographic()
      .fitExtent(
        [
          [2, 2],
          [size - 2, size - 2],
        ],
        { type: "Sphere" },
      )
      .rotate([rotation.current[0], rotation.current[1], 0]);
    const path = geoPath(projection, context);
    const centre: [number, number] = [-rotation.current[0], -rotation.current[1]];

    context.beginPath();
    path({ type: "Sphere" });
    context.fillStyle = "#ffffff";
    context.fill();
    context.beginPath();
    path(geoGraticule10());
    context.strokeStyle = "#f1f1f1";
    context.lineWidth = 0.6;
    context.stroke();

    const small: { country: Country; fill: string }[] = [];
    if (world) {
      for (const country of world.countries) {
        const list = country.iso ? byIso.get(country.iso) : undefined;
        const fill = list?.length ? intensityColor(heaviest(list).intensity) : LAND;
        context.beginPath();
        path(country as GeoPermissibleObjects);
        context.fillStyle = fill;
        context.fill();
        context.strokeStyle = "#ffffff";
        context.lineWidth = 0.5;
        context.stroke();
        if (fill !== LAND) {
          const area = path.area(country as GeoPermissibleObjects);
          if (area > 0 && area < SMALL_AREA) small.push({ country, fill });
        }
      }
      if (focus) {
        for (const iso of focus.countries) {
          const country = world.byIso.get(iso);
          if (!country) continue;
          context.beginPath();
          path(country as GeoPermissibleObjects);
          context.strokeStyle = "#1a1a1a";
          context.lineWidth = 1.1;
          context.stroke();
        }
      }
      // A country too small to see gets a dot in its colour, as on /kaart
      for (const { country, fill } of small) {
        const point = geoCentroid(country as GeoPermissibleObjects) as [number, number];
        if (geoDistance(point, centre) > Math.PI / 2 - 0.05) continue;
        const projected = projection(point);
        if (!projected) continue;
        context.beginPath();
        context.arc(projected[0], projected[1], 6, 0, Math.PI * 2);
        context.fillStyle = "#ffffff";
        context.fill();
        context.beginPath();
        context.arc(projected[0], projected[1], 4, 0, Math.PI * 2);
        context.fillStyle = fill;
        context.fill();
      }
    }

    const dots: Dot[] = [];
    if (world && !focus) {
      const smallIso = new Set(small.map((entry) => entry.country.iso));
      const withNews = shown.filter((conflict) => conflict.count > 0).sort((a, b) => b.count - a.count);
      for (const conflict of withNews) {
        const point = centreOf(conflict, world);
        if (!point || geoDistance(point, centre) > Math.PI / 2 - 0.05) continue;
        const projected = projection(point);
        if (!projected) continue;
        const [x, y] = projected;
        const r = Math.max(3.5, Math.sqrt(conflict.count / maxCount) * (size / 440) * 17);
        const hidden = conflict.countries.every((iso) => smallIso.has(iso) || !world.byIso.has(iso));
        if (hidden) {
          // Its countries are too small to show their colour: a ring in that colour around the dot
          context.beginPath();
          context.arc(x, y, r + 7, 0, Math.PI * 2);
          context.fillStyle = "#ffffff";
          context.fill();
          context.beginPath();
          context.arc(x, y, r + 5.5, 0, Math.PI * 2);
          context.fillStyle = intensityColor(conflict.intensity);
          context.fill();
        }
        context.beginPath();
        context.arc(x, y, r + 2, 0, Math.PI * 2);
        context.fillStyle = "#ffffff";
        context.fill();
        context.beginPath();
        context.arc(x, y, r, 0, Math.PI * 2);
        context.fillStyle = NEWS_BLUE;
        context.fill();
        dots.push({ x, y, r, conflict });
      }
    }

    context.beginPath();
    path({ type: "Sphere" });
    context.strokeStyle = "#e2e2e2";
    context.lineWidth = 1;
    context.stroke();
    scene.current = { projection, dots };
  }, [byIso, focus, maxCount, shown, size, world]);

  useEffect(draw, [draw]);

  // A canvas the browser emptied (a lost context) is painted again
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    element.addEventListener("contextrestored", draw);
    return () => element.removeEventListener("contextrestored", draw);
  }, [draw, size]);

  /** The conflicts under a point: a dot first, else the country's, most news first. */
  const hit = (x: number, y: number): Conflict[] => {
    const current = scene.current;
    if (!current || !world) return [];
    let best: { d: number; conflict: Conflict } | null = null;
    for (const dot of current.dots) {
      const d = Math.hypot(dot.x - x, dot.y - y);
      if (d <= Math.max(dot.r + 4, 14) && (!best || d < best.d)) best = { d, conflict: dot.conflict };
    }
    if (best) return [best.conflict];
    if (Math.hypot(x - size / 2, y - size / 2) > size / 2) return [];
    const point = current.projection.invert?.([x, y]);
    if (!point) return [];
    for (const country of world.countries) {
      const list = country.iso ? byIso.get(country.iso) : undefined;
      if (!list?.length) continue;
      if (geoContains(country as GeoPermissibleObjects, point)) {
        return [...list].sort((a, b) => b.count - a.count || weight(a) - weight(b));
      }
    }
    return [];
  };

  const local = (event: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const box = event.currentTarget.getBoundingClientRect();
    const scale = box.width ? size / box.width : 1;
    return [(event.clientX - box.left) * scale, (event.clientY - box.top) * scale];
  };

  const interactive = !focus;

  const onPointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (!interactive) return;
    drag.current = { x: event.clientX, y: event.clientY, start: [...rotation.current], moved: false, id: event.pointerId };
    setTip(null);
  };

  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (!interactive) return;
    const current = drag.current;
    if (current && current.id === event.pointerId) {
      const dx = event.clientX - current.x;
      const dy = event.clientY - current.y;
      if (!current.moved && Math.hypot(dx, dy) < TAP_SLOP) return;
      if (!current.moved) {
        current.moved = true;
        event.currentTarget.setPointerCapture?.(event.pointerId);
      }
      const degrees = 180 / Math.max(size, 1);
      // A finger only turns sideways: up and down belongs to the page
      const tilt = event.pointerType === "touch" ? 0 : -dy * degrees;
      rotation.current = [current.start[0] + dx * degrees, Math.max(-65, Math.min(65, current.start[1] + tilt))];
      draw();
      return;
    }
    if (event.pointerType !== "mouse") return;
    const [x, y] = local(event);
    const found = hit(x, y);
    event.currentTarget.style.cursor = found.length ? "pointer" : "grab";
    const box = event.currentTarget.getBoundingClientRect();
    setTip(found.length ? { x: event.clientX - box.left, y: event.clientY - box.top, lines: found.slice(0, 3) } : null);
  };

  const onPointerUp = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const current = drag.current;
    drag.current = null;
    if (!interactive || !current || current.moved) return;
    const [x, y] = local(event);
    const found = hit(x, y);
    if (found.length) onOpen?.(found[0].id);
  };

  const colouredIds = useMemo(() => [...new Set([...byIso.values()].flat().map((conflict) => conflict.id))].sort().join(" "), [byIso]);

  return (
    <div ref={wrapper} className={`relative aspect-square w-full ${className}`}>
      {size ? (
        <canvas
          ref={canvas}
          width={size}
          height={size}
          style={{ touchAction: "pan-y" }}
          className={`absolute inset-0 block h-full w-full select-none ${interactive ? "cursor-grab active:cursor-grabbing" : ""}`}
          role="img"
          aria-label={label}
          data-testid={focus ? "conflict-mini-globe" : "conflict-globe"}
          data-conflicts={colouredIds}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={() => setTip(null)}
          onPointerCancel={() => {
            drag.current = null;
          }}
        />
      ) : null}
      {tip ? (
        <div
          className="pointer-events-none absolute z-10 max-w-[240px] -translate-x-1/2 rounded-xl bg-ink-900 px-2.5 py-1.5 text-[12.5px] leading-snug text-white"
          style={{ left: tip.x, top: tip.y, transform: "translate(-50%, calc(-100% - 12px))" }}
        >
          {tip.lines.map((conflict) => (
            <p key={conflict.id}>
              <b className="font-semibold">{conflict.label}</b>
              <br />
              {plural(conflict.count, "bericht", "berichten")} · {conflict.intensity ? INTENSITY_SHORT[conflict.intensity] : "niet op de lijst"}
            </p>
          ))}
        </div>
      ) : null}
    </div>
  );
}
