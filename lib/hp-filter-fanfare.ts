import { RUNNERS, type FlowEvent } from "./hp-operation-summary";

const MAX_EVENT_AGE_MS = 90_000;
const liveRunnerNames = new Set<string>(RUNNERS.map(([, name]) => name));

export function claimNewFilterPasses(
  events: readonly FlowEvent[],
  seen: Map<string, number>,
  enabledAt: number,
  checkedAt: number,
): FlowEvent[] {
  if (!Number.isFinite(checkedAt) || checkedAt <= enabledAt) return [];
  const oldest = checkedAt - MAX_EVENT_AGE_MS;
  for (const [id, at] of seen) {
    if (at < oldest) seen.delete(id);
  }
  const fresh: { event: FlowEvent; at: number }[] = [];
  for (const event of events) {
    if (event.kind !== "SIGNAL" || !event.id || !liveRunnerNames.has(event.logic) || seen.has(event.id)) continue;
    const at = Date.parse(event.at);
    if (!Number.isFinite(at) || at <= enabledAt || at < oldest || at > checkedAt) continue;
    seen.set(event.id, at);
    fresh.push({ event, at });
  }
  return fresh.sort((a, b) => a.at - b.at).map(row => row.event);
}
