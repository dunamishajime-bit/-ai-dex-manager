import React from "react";

type View = Readonly<{observing:boolean;transport:string;protection:string;asOf:string}>;
const unknownView:View={observing:false,transport:"未確認",protection:"未確認",asOf:"未取得"};

/** Display only. An observation is a server report, not fresh venue readback
 * by this browser and never an entry/exit or certificate permission. */
export function h48NativeShadowView(raw:unknown,available:boolean):View{
  if(!available||!raw||typeof raw!=="object"||Array.isArray(raw))return unknownView;
  const r=raw as Record<string,unknown>;
  if(r.source!=="NATIVE_SHADOW"||r.readOnly!==true||r.tradingMutation!==0||
    r.orderAuthority!==false||r.formalSizingVerified!==false||r.formalDdVerified!==false)return unknownView;
  const transport=r.transport==="NOT_CONFIGURED"?"未接続":
    r.transport==="READ_FAILED"?"取得失敗":r.transport==="READ_ONLY_SOURCE"?"読取専用":"未確認";
  const validTime=typeof r.asOf==="number"&&Number.isSafeInteger(r.asOf)&&r.asOf>0&&r.asOf<=8.64e15;
  const asOf=validTime?new Date(r.asOf as number).toISOString():"未取得";
  const observing=r.status==="OBSERVE"&&r.transport==="READ_ONLY_SOURCE"&&validTime&&
    (r.protection==="REPORTED_VERIFIED"||r.protection==="UNKNOWN");
  return {observing,transport,asOf,protection:observing&&r.protection==="REPORTED_VERIFIED"?"受信時点の確認報告":"未確認"};
}

export function H48NativeShadowPanel({observation,available}:Readonly<{observation:unknown;available:boolean}>){
  const v=h48NativeShadowView(observation,available);
  return <section aria-label="H48 Native SHADOW" className="panel-gold min-w-0 overflow-hidden rounded-[26px] p-4 md:p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-sm font-bold text-white">H48 Native SHADOW（読取専用）</h2>
      <span className={"rounded-full border px-3 py-1.5 text-xs font-bold "+(v.observing?
        "border-sky-400/40 bg-sky-500/10 text-sky-200":"border-amber-400/40 bg-amber-500/10 text-amber-200")}>
        {v.observing?"観測報告":"HOLD / 未確認"}</span>
    </div>
    <p className="mt-2 text-xs leading-5 text-white/60">旧HYPE Runnerの状態とは独立した観測情報です。実際の注文許可・証明書・正式DDの証跡ではありません。</p>
    <dl className="mt-3 grid min-w-0 gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {[
        ["観測受信元",v.transport],["STOP8",v.protection],["観測時刻 (UTC)",v.asOf],
        ["注文権限","なし"],["正式数量","未確認"],["正式累積DD","未確認"],
      ].map(([label,value])=><div key={label} className="min-w-0 rounded-xl border border-white/10 bg-black/20 p-3">
        <dt className="text-[11px] text-white/45">{label}</dt>
        <dd className="mt-1 break-words text-sm font-semibold text-white/85">{value}</dd>
      </div>)}
    </dl>
  </section>;
}