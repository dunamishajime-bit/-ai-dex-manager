import {nextAsterSignerNonce} from "../../lib/aster-shared-nonce";
async function main(){
 const [dir,now,count]=process.argv.slice(2);const values:string[]=[];
 for(let i=0;i<Number(count);i++)values.push(await nextAsterSignerNonce({
  signer:"0x"+"99".repeat(20),chainId:1666,stateDir:dir,nowMs:Number(now)}));
 console.log(JSON.stringify(values));
}main().catch(()=>{console.error("NONCE_WORKER_FAILED");process.exitCode=1;});
