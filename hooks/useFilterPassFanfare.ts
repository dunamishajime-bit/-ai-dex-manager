"use client";

import { useEffect, useRef, useState } from "react";
import { claimNewFilterPasses } from "@/lib/hp-filter-fanfare";
import type { OperationSummary } from "@/lib/hp-operation-summary";

const CLIP = "/audio/filter-pass-palace-fanfare.mp3";
type Player = {
  context: AudioContext;
  buffer: AudioBuffer | null;
  enabledAt: number;
  nextStart: number;
  seen: Map<string, number>;
};

function playFanfare(player: Player) {
  const buffer = player.buffer;
  if (!buffer) return;
  const source = player.context.createBufferSource();
  source.buffer = buffer;
  source.connect(player.context.destination);
  source.onended = () => source.disconnect();
  const start = Math.max(player.context.currentTime, player.nextStart);
  source.start(start);
  player.nextStart = start + buffer.duration + 0.10;
}

export function useFilterPassFanfare(summary: OperationSummary | null) {
  const [state, setState] = useState<"off" | "loading" | "on" | "retry">("off");
  const player = useRef<Player | null>(null);

  useEffect(() => () => {
    const current = player.current;
    player.current = null;
    if (current) void current.context.close().catch(() => {});
  }, []);

  useEffect(() => {
    const current = player.current;
    if (state !== "on" || !current?.buffer || !summary || document.visibilityState === "hidden") return;
    if (current.context.state !== "running") return;
    const events = claimNewFilterPasses(summary.events, current.seen, current.enabledAt, Date.parse(summary.checkedAt));
    events.forEach(() => playFanfare(current));
  }, [state, summary]);

  async function toggle() {
    if (player.current?.context.state === "running" || state === "loading") {
      const current = player.current;
      player.current = null;
      setState("off");
      if (current) await current.context.close().catch(() => {});
      return;
    }

    const interrupted = player.current;
    player.current = null;
    if (interrupted) void interrupted.context.close().catch(() => {});
    let next: Player | null = null;
    try {
      const context = new AudioContext();
      next = { context, buffer: null, enabledAt: Date.now(), nextStart: 0, seen: new Map() };
      player.current = next;
      setState("loading");
      await context.resume();
      const file = await fetch(CLIP);
      if (!file.ok) throw new Error("Filter fanfare unavailable");
      next.buffer = await context.decodeAudioData(await file.arrayBuffer());
      if (player.current !== next) return;
      playFanfare(next);
      setState("on");
      context.onstatechange = () => {
        if (player.current === next) setState(context.state === "running" ? "on" : "retry");
      };
    } catch {
      if (player.current !== next) return;
      player.current = null;
      setState("retry");
      if (next) await next.context.close().catch(() => {});
    }
  }

  return { state, toggle };
}
