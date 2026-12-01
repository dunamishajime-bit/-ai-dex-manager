/** Adopted R21_ONE contract restored from the frozen research replay. */
import type {Route} from "./stable4-research-decision-observation";
export const R21_GROSS = .30 as const;
export const R21_COOLDOWN_MS = 12 * 3_600_000;
export const R21_ROUTE_FAMILY = "R21" as const;
export const R21_ROUTES = ["R21_OLD24", "R21_NEW48"] as const;
export type AdoptedR21Route = typeof R21_ROUTES[number];
export function isAdoptedR21Route(route: string): route is AdoptedR21Route { return (R21_ROUTES as readonly string[]).includes(route); }
export function adoptedR21HoldHours(route: Route | AdoptedR21Route): number {
  if (!isAdoptedR21Route(route)) throw Error("R21_ROUTE_INVALID");
  return route === "R21_OLD24" ? 24 : 48;
}
export function adoptedR21StopPrice(route: Route | AdoptedR21Route, average: number): number {
  if (!isAdoptedR21Route(route) || !Number.isFinite(average) || average <= 0) throw Error("R21_STOP_INPUT_INVALID");
  return average * 1.08;
}
export type R21ClosedM5 = Readonly<{ openTs: number; open: number; high: number; low: number; close: number; observedAt: number }>;
export type R21Exit = Readonly<{ exitTs: number; price: number; reason: "R21_HARD_STOP8" | "R21_TARGET"; priceModelOnly: true }>;
export function adoptedR21M5Exit(route: Route | AdoptedR21Route, entryTs: number, average: number, bar: R21ClosedM5, expectedOpenTs: number, observedAt: number): R21Exit | null {
  if (!isAdoptedR21Route(route) || !Number.isSafeInteger(entryTs) || entryTs % 3_600_000 !== 0
    || !Number.isSafeInteger(observedAt) || !Number.isSafeInteger(bar.openTs) || bar.openTs !== expectedOpenTs
    || bar.openTs < entryTs || bar.openTs >= entryTs + adoptedR21HoldHours(route) * 3_600_000
    || bar.openTs + 300_000 > observedAt || bar.observedAt < bar.openTs + 300_000 || bar.observedAt > observedAt
    || ![average, bar.open, bar.high, bar.low, bar.close].every(x => Number.isFinite(x) && x > 0)
    || bar.low > Math.min(bar.open, bar.close) || bar.high < Math.max(bar.open, bar.close)) throw Error("R21_M5_CLOCK_OR_BAR_INVALID");
  const stop = adoptedR21StopPrice(route, average), target = average * .92;
  if (bar.high >= stop) return { exitTs: bar.openTs + 300_000, price: Math.max(bar.open, stop), reason: "R21_HARD_STOP8", priceModelOnly: true };
  if (route === "R21_NEW48" && bar.low <= target) return { exitTs: bar.openTs + 300_000, price: target, reason: "R21_TARGET", priceModelOnly: true };
  return null;
}
export type R21Candidate = Readonly<{ symbol: string; route: AdoptedR21Route; signalTs: number; eligibleEntryTs: number; requestedGross: number; side: "SHORT"; shadow: true; orderEnabled: false }>;
export function validateAdoptedR21Candidate(candidate: R21Candidate): void {
  if (!candidate || !candidate.symbol.endsWith("USDT") || !candidate.symbol || !isAdoptedR21Route(candidate.route)
    || !Number.isSafeInteger(candidate.signalTs) || candidate.signalTs <= 0 || candidate.signalTs % 3_600_000 !== 0
    || candidate.eligibleEntryTs !== candidate.signalTs || candidate.requestedGross !== R21_GROSS || candidate.side !== "SHORT"
    || candidate.shadow !== true || candidate.orderEnabled !== false) throw Error("R21_FROZEN_CANDIDATE_CONTRACT");
}

