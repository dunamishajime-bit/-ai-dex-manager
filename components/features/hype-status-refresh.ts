/** Latest-request-only transport coordination for read-only HP status.
 * Abort is best effort; a transport may still settle after cancellation.
 * The controller identity, not the response's timestamps, decides ownership.
 */
type RefreshCallbacks<T>=Readonly<{
  start:()=>void;success:(data:T)=>void;failure:(error:unknown)=>void;finish:()=>void;
}>;
export function createHypeStatusRefresh<T>(){
  let current:AbortController|undefined;
  const cancel=()=>{
    const previous=current;
    current=undefined;
    previous?.abort();
  };
  return {
    cancel,
    async run(read:(signal:AbortSignal)=>Promise<T>,callbacks:RefreshCallbacks<T>){
      cancel();
      const active=new AbortController();
      current=active;
      callbacks.start();
      try{
        const result=await read(active.signal);
        if(current===active)callbacks.success(result);
      }catch(error){
        if(current===active)callbacks.failure(error);
      }finally{
        if(current===active){
          current=undefined;
          callbacks.finish();
        }
      }
    },
  };
}
