"use client";
import { useEffect, useState } from "react";
import { useAuth } from "@/context/AuthContext";
import type { OperationSummary } from "@/lib/hp-operation-summary";
// Share a single in-flight request across header/home/dashboard.
let cached: OperationSummary|null=null;
let receivedAt=0;
let pending:Promise<OperationSummary|null>|null=null;
function load() {
  if (cached && Date.now()-receivedAt<25_000) return Promise.resolve(cached);
  pending ??= fetch("/api/system/operation-summary",{cache:"no-store",credentials:"same-origin"}).then(async r=>{
    if(!r.ok) throw Error("summary unavailable");
    const result=await r.json() as OperationSummary;
    if(result.ok!==true) throw Error("summary unavailable");
    cached=result;receivedAt=Date.now();return result;
  }).catch(()=>{cached=null;return null;}).finally(()=>{pending=null;});
  return pending;
}
export function useOperationSummary() {
  const {isAuthenticated}=useAuth();
  const [snapshot,setSnapshot]=useState<OperationSummary|null>(null);
  useEffect(()=>{
    if(!isAuthenticated){cached=null;setSnapshot(null);return;}
    let disposed=false;
    const refresh=async()=>{if(document.visibilityState==="hidden")return;const data=await load();if(!disposed)setSnapshot(data);};
    void refresh();const timer=window.setInterval(refresh,30_000);
    document.addEventListener("visibilitychange",refresh);
    return()=>{disposed=true;window.clearInterval(timer);document.removeEventListener("visibilitychange",refresh);};
  },[isAuthenticated]);
  return snapshot;
}
