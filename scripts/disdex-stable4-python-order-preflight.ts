import {assertCurrentStable4PreOrderDd,isNewExposureOrder,prepareStable4SignedOrder} from "../lib/stable4-live-preorder-dd";
import {hasValidRunnerOrderPermit} from "../lib/runner-order-permit";
async function permit(){
 return hasValidRunnerOrderPermit({
  runtimeSha:String(process.env.DISDEX_RUNNER_ORDER_SOURCE_SHA||""),runner:"V52",scope:"V52",operation:"V52_SCOPED_ORDER_ENABLE",
  planSha256:String(process.env.DISDEX_RUNNER_ORDER_PLAN_SHA256||""),approvalId:String(process.env.DISDEX_RUNNER_ORDER_APPROVAL_ID||""),
  permitPath:process.env.DISDEX_RUNNER_ORDER_PERMIT_PATH,
 });
}
async function main(){
 const mode=process.argv[2];
 if(process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true"||process.env.DISDEX_STABLE4_DD_RUNNER!=="V52")throw Error("V52_DD_CONTEXT_REQUIRED");
 if(mode==="--permit-only"){if(!await permit())throw Error("V52_SCOPED_PERMIT_INVALID");}
 else if(mode==="--entry-readiness"){await assertCurrentStable4PreOrderDd();if(!await permit())throw Error("V52_SCOPED_PERMIT_INVALID");}
 else if(mode==="--prepare-order"){
  let text="";for await(const chunk of process.stdin){text+=chunk.toString();if(text.length>32000)throw Error("V52_ORDER_INPUT_TOO_LARGE");}
  const input=JSON.parse(text);
  if(!["POST","PUT"].includes(input.method)||!["/fapi/v3/order","/fapi/v3/algoOrder","/fapi/v3/batchOrders"].includes(input.path)
   ||!input.params||typeof input.params!=="object"||Array.isArray(input.params))throw Error("V52_ORDER_INPUT_INVALID");
  if(isNewExposureOrder(input.method,input.path,input.params)&&!await permit())throw Error("V52_SCOPED_PERMIT_INVALID");
  await prepareStable4SignedOrder(input.method,input.path,input.params);
 }else throw Error("V52_ORDER_MODE_INVALID");
 console.log(JSON.stringify({allowed:true,mode,ordersSent:0}));
}
if(require.main===module)main().catch(()=>{console.log(JSON.stringify({allowed:false,mode:process.argv[2],ordersSent:0}));process.exitCode=1;});
