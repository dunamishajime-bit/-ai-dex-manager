import type {Readable} from "node:stream";

/** One newline-delimited signed token; never persist or log its contents. */
export function readIsolatedRenewalToken(input:Readable, timeoutMs=60_000):Promise<string> {
  return new Promise((resolve,reject)=>{
    let bytes=Buffer.alloc(0),settled=false;
    const finish=(error?:Error,token?:string)=>{
      if(settled)return;settled=true;clearTimeout(timer);
      input.removeListener("data",data);input.removeListener("end",ended);input.removeListener("error",errored);
      input.destroy();error?reject(error):resolve(token!);
    };
    const ended=()=>finish(Error("V4_SCOPED_ROOT_PREFLIGHT_RENEWAL_CLOSED"));
    const errored=()=>finish(Error("V4_SCOPED_ROOT_PREFLIGHT_RENEWAL_TRANSPORT"));
    const data=(chunk:Buffer|string)=>{
      bytes=Buffer.concat([bytes,Buffer.from(chunk)]);
      if(bytes.length>16_385)return finish(Error("V4_SCOPED_ROOT_PREFLIGHT_RENEWAL_ENCODING"));
      const at=bytes.indexOf(10);if(at<0)return;
      const token=bytes.subarray(0,at).toString("ascii");
      if(at!==bytes.length-1||!(/^[A-Za-z0-9+/]{1,16382}={0,2}$/).test(token))
        return finish(Error("V4_SCOPED_ROOT_PREFLIGHT_RENEWAL_ENCODING"));
      finish(undefined,token);
    };
    const timer=setTimeout(()=>finish(Error("V4_SCOPED_ROOT_PREFLIGHT_RENEWAL_TIMEOUT")),timeoutMs);
    input.on("data",data);input.once("end",ended);input.once("error",errored);input.resume();
  });
}
