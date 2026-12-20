import type { LivePortfolioSnapshot } from "@/hooks/useLivePortfolio";
import { jstTime, type OwnerPosition } from "@/lib/hp-operation-summary";

export function PositionExitSchedule({
  owner, positionSource, checkedAt,
}: {
  owner: OwnerPosition | null;
  positionSource: LivePortfolioSnapshot["positionSource"] | undefined;
  checkedAt: string | undefined;
}) {
  const confirmed = positionSource === "POSITION_RISK" || positionSource === "ACCOUNT_SNAPSHOT";
  const schedule = confirmed ? owner?.exitSchedule : null;
  const overdue = schedule && checkedAt && Date.parse(schedule.at) <= Date.parse(checkedAt);
  const status = schedule?.basis === "TRIGGERED"
    ? "決済条件成立・建玉あり"
    : overdue ? "予定時刻経過・建玉あり" : "保有期限・条件成立で早期決済あり";

  return (
    <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-xs">
      <span className="text-slate-300">決済予定日時</span>
      {schedule ? <>
        <time dateTime={schedule.at} className="font-semibold tabular-nums text-sky-100">
          {jstTime(schedule.at)} JST
        </time>
        <span className="text-[10px] text-slate-400">{status}</span>
      </> : <span className="text-slate-400">未確認</span>}
    </p>
  );
}
