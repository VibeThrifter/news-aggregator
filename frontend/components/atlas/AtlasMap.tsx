"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { AtlasPoint, AtlasTopic } from "@/lib/atlas/data";
import { core, fitTo, nearest, placeLabels, zoomAt, type View } from "@/lib/atlas/view";

const BLUE = "#1F75CE";
const ORANGE = "#FF6600";
const LOOSE = "rgba(128,128,128,0.28)";
const IN_TOPIC = "rgba(74,74,74,0.55)";
const NEAR_TOPIC = "rgba(26,26,26,0.75)";
const FADED = "rgba(128,128,128,0.10)";

interface Props {
  points: AtlasPoint[];
  topics: AtlasTopic[];
  selected: number | null;
  /** Neighbouring topics of the selected one: their names stay in view */
  nearIds: Set<number>;
  hits: Set<number> | null;
  /** Inclusive day range (yyyymmdd); dots outside it fade */
  range: [number, number] | null;
  marked: number | null;
  /** Changes when the map should zoom to the selected topic */
  focusKey: string;
  onTopic: (id: number) => void;
  onItem: (id: number) => void;
}

export function AtlasMap({ points, topics, selected, nearIds, hits, range, marked, focusKey, onTopic, onItem }: Props) {
  const wrap = useRef<HTMLDivElement | null>(null);
  const canvas = useRef<HTMLCanvasElement | null>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [view, setView] = useState<View | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef<{ moved: boolean; startX: number; startY: number; dist: number | null }>({
    moved: false,
    startX: 0,
    startY: 0,
    dist: null,
  });

  const whole = useMemo(
    () => ({
      x0: Math.min(...points.map((p) => p.x)),
      y0: Math.min(...points.map((p) => p.y)),
      x1: Math.max(...points.map((p) => p.x)),
      y1: Math.max(...points.map((p) => p.y)),
    }),
    [points],
  );
  const minScale = size.width ? fitTo(whole, size.width, size.height).scale * 0.8 : 1;
  const maxScale = minScale * 60;

  useEffect(() => {
    const element = wrap.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      setSize({ width: Math.round(entry.contentRect.width), height: Math.round(entry.contentRect.height) });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // Zoom to the chosen topic (or the whole map) when asked
  useEffect(() => {
    if (!size.width) return;
    const members = selected === null ? [] : points.filter((p) => p.topic === selected);
    const box = members.length ? core(members) : null;
    if (!box) {
      setView(fitTo(whole, size.width, size.height));
      return;
    }
    const padX = Math.max((box.x1 - box.x0) * 0.6, 0.03);
    const padY = Math.max((box.y1 - box.y0) * 0.6, 0.03);
    setView(
      fitTo({ x0: box.x0 - padX, y0: box.y0 - padY, x1: box.x1 + padX, y1: box.y1 + padY }, size.width, size.height),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusKey, size.width, size.height]);

  // Draw
  useEffect(() => {
    const element = canvas.current;
    if (!element || !view || !size.width) return;
    const ratio = window.devicePixelRatio || 1;
    element.width = size.width * ratio;
    element.height = size.height * ratio;
    const ctx = element.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, size.width, size.height);
    const grow = Math.min(2.2, Math.max(1, Math.log2(view.scale / minScale + 1)));
    const layers: [AtlasPoint, string][] = [];
    const front: [AtlasPoint, string][] = [];
    for (const point of points) {
      const inRange = !range || (point.day >= range[0] && point.day <= range[1]);
      let color = point.topic === null ? LOOSE : point.topic !== null && nearIds.has(point.topic) ? NEAR_TOPIC : IN_TOPIC;
      if (!inRange) color = FADED;
      if (hits && hits.has(point.id) && inRange) front.push([point, ORANGE]);
      else if (point.topic !== null && point.topic === selected && inRange) front.push([point, BLUE]);
      else layers.push([point, color]);
    }
    const draw = ([point, color]: [AtlasPoint, string], ring: boolean) => {
      const radius = (1.3 + Math.sqrt(point.outlets) * 0.55) * grow;
      const sx = point.x * view.scale + view.ox;
      const sy = point.y * view.scale + view.oy;
      if (sx < -10 || sy < -10 || sx > size.width + 10 || sy > size.height + 10) return;
      ctx.beginPath();
      ctx.arc(sx, sy, radius, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      if (ring) {
        ctx.lineWidth = 1;
        ctx.strokeStyle = "#ffffff";
        ctx.stroke();
      }
    };
    layers.forEach((entry) => draw(entry, false));
    front.forEach((entry) => draw(entry, true));
    const mark = marked === null ? null : points.find((p) => p.id === marked);
    if (mark) {
      const sx = mark.x * view.scale + view.ox;
      const sy = mark.y * view.scale + view.oy;
      ctx.beginPath();
      ctx.arc(sx, sy, 9 * grow, 0, Math.PI * 2);
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#1a1a1a";
      ctx.stroke();
    }
  }, [points, view, size, selected, nearIds, hits, range, marked, minScale]);

  const labels = useMemo(() => {
    if (!view || !size.width) return [];
    const input = topics
      .filter((topic) => topic.level === 2 && topic.x !== null && topic.y !== null)
      .map((topic) => ({
        id: topic.id,
        text: topic.label,
        x: topic.x as number,
        y: topic.y as number,
        weight: topic.count + (nearIds.has(topic.id) ? 10000 : 0),
      }));
    return placeLabels(input, view, size.width, size.height, 7.2, 28, selected);
  }, [topics, view, size, nearIds, selected]);

  const setClamped = useCallback(
    (next: View) => {
      setView({ ...next, scale: Math.min(maxScale, Math.max(minScale, next.scale)) });
    },
    [minScale, maxScale],
  );

  // Zooming the map never moves the page: React's wheel listener is passive (the page scrolls along),
  // so the wheel, a trackpad pinch (a wheel with ctrlKey) and Safari's gesture events are caught here
  useEffect(() => {
    const element = wrap.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const speed = event.ctrlKey ? 0.01 : 0.0015;
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      setView((current) => (current ? zoomAt(current, x, y, Math.exp(-event.deltaY * speed), minScale, maxScale) : current));
    };
    const stop = (event: Event) => event.preventDefault();
    element.addEventListener("wheel", onWheel, { passive: false });
    element.addEventListener("gesturestart", stop);
    element.addEventListener("gesturechange", stop);
    return () => {
      element.removeEventListener("wheel", onWheel);
      element.removeEventListener("gesturestart", stop);
      element.removeEventListener("gesturechange", stop);
    };
  }, [minScale, maxScale]);

  const onPointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    const rect = event.currentTarget.getBoundingClientRect();
    pointers.current.set(event.pointerId, { x: event.clientX - rect.left, y: event.clientY - rect.top });
    if (pointers.current.size === 1) {
      gesture.current = { moved: false, startX: event.clientX, startY: event.clientY, dist: null };
    } else {
      gesture.current.moved = true;
      const [a, b] = [...pointers.current.values()];
      gesture.current.dist = Math.hypot(a.x - b.x, a.y - b.y);
    }
  };

  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const previous = pointers.current.get(event.pointerId);
    if (!previous || !view) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const current = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    pointers.current.set(event.pointerId, current);
    if (pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (gesture.current.dist) {
        setView(zoomAt(view, (a.x + b.x) / 2, (a.y + b.y) / 2, dist / gesture.current.dist, minScale, maxScale));
      }
      gesture.current.dist = dist;
      return;
    }
    if (Math.hypot(event.clientX - gesture.current.startX, event.clientY - gesture.current.startY) > 5) {
      gesture.current.moved = true;
    }
    if (gesture.current.moved) {
      setClamped({ ...view, ox: view.ox + current.x - previous.x, oy: view.oy + current.y - previous.y });
    }
  };

  const onPointerUp = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    pointers.current.delete(event.pointerId);
    if (pointers.current.size > 0) {
      gesture.current.dist = null;
      return;
    }
    if (gesture.current.moved || !view) return;
    const hit = nearest(points, view, event.clientX - rect.left, event.clientY - rect.top);
    if (!hit) return;
    if (hit.topic !== null && hit.topic !== selected) onTopic(hit.topic);
    else onItem(hit.id);
  };

  const zoomButton = (factor: number) => {
    if (!view) return;
    setView(zoomAt(view, size.width / 2, size.height / 2, factor, minScale, maxScale));
  };

  return (
    <div
      ref={wrap}
      className="relative h-[clamp(340px,60vh,580px)] w-full touch-none overscroll-contain overflow-hidden rounded-2xl border border-paper-300 bg-paper-50"
    >
      <canvas
        ref={canvas}
        className="absolute inset-0 h-full w-full cursor-grab touch-none active:cursor-grabbing"
        style={{ width: size.width, height: size.height }}
        aria-label="Kaart van de onderwerpen in het nieuws"
        role="img"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
      />
      {labels.map((label) => {
        const active = label.id === selected;
        const near = nearIds.has(label.id);
        return (
          <button
            key={label.id}
            type="button"
            onClick={() => onTopic(label.id)}
            className={`absolute whitespace-nowrap rounded-full border px-2.5 py-1 text-[12.5px] font-semibold shadow-sm transition-colors ${
              active
                ? "border-accent-blue bg-accent-blue text-paper-50"
                : near
                  ? "border-ink-700 bg-paper-50 text-ink-900"
                  : "border-paper-300 bg-paper-50/90 text-ink-700 hover:border-ink-400"
            }`}
            style={{ left: label.left, top: label.top }}
          >
            {label.text}
          </button>
        );
      })}
      <div className="absolute bottom-3 right-3 flex flex-col gap-1.5">
        {[
          { label: "+", title: "Inzoomen", action: () => zoomButton(1.6) },
          { label: "−", title: "Uitzoomen", action: () => zoomButton(1 / 1.6) },
        ].map((button) => (
          <button
            key={button.title}
            type="button"
            onClick={button.action}
            aria-label={button.title}
            className="flex h-10 w-10 items-center justify-center rounded-full border border-paper-300 bg-paper-50 text-lg font-semibold text-ink-800 shadow-sm hover:bg-paper-200"
          >
            {button.label}
          </button>
        ))}
        <button
          type="button"
          onClick={() => size.width && setView(fitTo(whole, size.width, size.height))}
          className="flex h-10 items-center justify-center rounded-full border border-paper-300 bg-paper-50 px-3 text-xs font-semibold text-ink-800 shadow-sm hover:bg-paper-200"
        >
          Alles
        </button>
      </div>
    </div>
  );
}
