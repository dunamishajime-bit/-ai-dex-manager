import { randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";
import { requireSameOriginMutation } from "@/lib/server/request-security";
import { loadHpRunnerOrderObservation } from "@/lib/server/hp-runner-order-observation";
import { runNativeV4Backtest, V4_BT_RUNNER_SHA, type V4Progress } from "@/lib/bt-verification/v4-native-replay";
import { resolveV4Window, validV4Params, type V4Params, type V4Run } from "@/lib/bt-verification/v4-workspace";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const headers = {"Cache-Control":"private, no-store, max-age=0"};
type Job = { id:string; expires:number; key:string; status:"running"|"complete"|"failed"; progress?:V4Progress; run?:V4Run; error?:string };
const JOB_TTL = 15*60_000;
let job:Job|undefined;
let starting=false;

function response(data:unknown,status=200) {
  return NextResponse.json(data,{status,headers});
}

export async function GET(request:NextRequest) {
  if(!requestHasSignedOwnerSession(request)) return response({error:"BT検証にはログインが必要です。"},401);
  if(!job||job.id!==request.nextUrl.searchParams.get("id")||Date.now()>=job.expires) {
    return response({error:"実行結果が見つかりません。実行し直してください。"},404);
  }
  return response({id:job.id,status:job.status,progress:job.progress,run:job.run,error:job.error});
}

export async function POST(request:NextRequest) {
  if(!requestHasSignedOwnerSession(request)) return response({error:"BT検証にはログインが必要です。"},401);
  try {requireSameOriginMutation(request);} catch {return response({error:"BT検証ページから実行してください。"},403);}
  const body:unknown=await request.json().catch(()=>null);
  if(!body||typeof body!=="object"||!("source" in body)||!("params" in body)||
     !(body.source==="historical"||body.source==="synthetic")||
     !body.params||typeof body.params!=="object"||!validV4Params(body.params as Record<string,unknown>)) {
    return response({error:"期間・資金・コストの設定を確認してください。"},400);
  }
  const {endDate,months,seed,scenario,initialJpy,feeBps,slippageBps}=body.params as V4Params;
  const params={endDate,months,seed,scenario,initialJpy,feeBps,slippageBps}, source=body.source;
  try {
    const {endAt}=resolveV4Window(endDate,months);
    if(endAt>Date.now()) return response({error:"終了日はUTCの昨日以前を指定してください。"},400);
  } catch {return response({error:"終了日を確認してください。"},400);}

  const key=JSON.stringify([params,source]);
  if(starting) return response({error:"別のBTを準備中です。少し待ってから実行してください。"},409);
  if(job?.status==="running") {
    return job.key===key ? response({id:job.id},202) : response({error:"別のBTを実行中です。完了後に実行してください。"},409);
  }

  starting=true;
  try {
    const observed=await loadHpRunnerOrderObservation();
    const runner=observed?.runners.find(row=>row.name==="V4"&&row.process==="RUNNING");
    if(runner?.sourceSha!==V4_BT_RUNNER_SHA) {
      return response({error:"本番V4のSHAが照合済みの版と一致しません。"},409);
    }
    const current:Job={id:randomUUID(),expires:Date.now()+JOB_TTL,key,status:"running"};
    job=current;
    void runNativeV4Backtest(params,source,runner.sourceSha,progress=>{current.progress=progress;}).then(run=>{
      current.run=run;current.status="complete";current.expires=Date.now()+JOB_TTL;
    }).catch(error=>{
      const detail=error instanceof Error?error.message:"";
      current.error=/^(市場データ|M5の|H1の|V4判定)/.test(detail) ? detail.slice(0,250) : "V4の判定・出口モデルを実行できませんでした。";
      console.warn("[bt-v4] run failed",detail.replace(/[^A-Za-z0-9_:., /-]/g,"").slice(0,180));
      current.status="failed";current.expires=Date.now()+JOB_TTL;
    });
    return response({id:current.id},202);
  } catch {
    return response({error:"本番V4の稼働版を照合できませんでした。"},503);
  } finally {
    starting=false;
  }
}
