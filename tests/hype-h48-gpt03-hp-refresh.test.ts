import {strict as assert} from "node:assert";
import {test} from "node:test";
import {createHypeStatusRefresh} from "../components/features/hype-status-refresh";

function deferred<T>(){
  let resolve!:(value:T)=>void,reject!:(reason:unknown)=>void;
  const promise=new Promise<T>((yes,no)=>{resolve=yes;reject=no;});
  return {promise,resolve,reject};
}
function fixture(){
  const refresh=createHypeStatusRefresh<string>();
  const state={data:"",error:"",loading:false};
  const callbacks={
    start:()=>{state.loading=true;},
    success:(data:string)=>{state.data=data;state.error="";},
    failure:(error:unknown)=>{state.error=String(error);},
    finish:()=>{state.loading=false;},
  };
  return {refresh,state,callbacks};
}
test("late success cannot restore a report after newest read fails",async()=>{
  const {refresh,state,callbacks}=fixture(),old=deferred<string>(),latest=deferred<string>();
  let firstSignal!:AbortSignal;
  const first=refresh.run(signal=>{firstSignal=signal;return old.promise;},callbacks);
  const second=refresh.run(()=>latest.promise,callbacks);
  assert.equal(firstSignal.aborted,true);assert.equal(state.loading,true);
  latest.reject("NEW_HOLD");await second;
  old.resolve("OLD_STOP8");await first;
  assert.deepEqual(state,{data:"",error:"NEW_HOLD",loading:false});
});
test("late failure cannot invalidate a newer successful report",async()=>{
  const {refresh,state,callbacks}=fixture(),old=deferred<string>(),latest=deferred<string>();
  const first=refresh.run(()=>old.promise,callbacks);
  const second=refresh.run(()=>latest.promise,callbacks);
  latest.resolve("NEW_REPORT");await second;
  old.reject("OLD_ERROR");await first;
  assert.deepEqual(state,{data:"NEW_REPORT",error:"",loading:false});
});
test("superseded completion cannot clear newest pending indicator",async()=>{
  const {refresh,state,callbacks}=fixture(),old=deferred<string>(),latest=deferred<string>();
  const first=refresh.run(()=>old.promise,callbacks);
  const second=refresh.run(()=>latest.promise,callbacks);
  old.resolve("OLD_STOP8");await first;
  assert.deepEqual(state,{data:"",error:"",loading:true});
  latest.resolve("NEW_HOLD");await second;
  assert.deepEqual(state,{data:"NEW_HOLD",error:"",loading:false});
});
test("unmount cancellation prevents late success and late failure callbacks",async()=>{
  for(const reject of [false,true]){
    const {refresh,state,callbacks}=fixture(),pending=deferred<string>();
    let signal!:AbortSignal;
    const run=refresh.run(s=>{signal=s;return pending.promise;},callbacks);
    refresh.cancel();assert.equal(signal.aborted,true);
    if(reject)pending.reject("LATE_FAILURE");else pending.resolve("LATE_REPORT");
    await run;
    assert.deepEqual(state,{data:"",error:"",loading:true});
  }
});
test("a cancelled generation cannot interfere with a restarted effect",async()=>{
  const {refresh,state,callbacks}=fixture(),old=deferred<string>(),latest=deferred<string>();
  const first=refresh.run(()=>old.promise,callbacks);
  refresh.cancel();
  const second=refresh.run(()=>latest.promise,callbacks);
  old.reject("CANCELLED");await first;
  assert.equal(state.loading,true);
  latest.resolve("NEW_REPORT");await second;
  assert.deepEqual(state,{data:"NEW_REPORT",error:"",loading:false});
});
