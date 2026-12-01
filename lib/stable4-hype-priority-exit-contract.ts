/**
 * Research-only representation of the adopted HYPE priority-exit rows.
 * The current H48+STOP8 production contract has no priority reducer. Keep
 * these rows visible, but fail closed until a new signed ownership contract is
 * issued; do not reuse the legacy HYPE/ZEC implementation.
 */
export const HYPE_PRIORITY_EXIT_ROWS=Object.freeze([
 {holdHours:40,route:"REC_X10"},
 {holdHours:4,route:"FAILED_BREAK_REV"},
 {holdHours:4,route:"REC_X03"},
 {holdHours:8,route:"R21_NEW48"},
] as const);
export type HypePriorityExitProof=Readonly<{
 signedExecutionVerified:boolean;
 ownerProofId?:string;
 reduceOnly:boolean;
 stop8Protected:boolean;
 accountLockVerified:boolean;
 remainingQuantityReadback:boolean;
 fillReadback:boolean;
 idempotencyKey?:string;
}>;
export type HypePriorityExitGate=Readonly<{
 status:"BLOCKED"|"ELIGIBLE_FOR_SEPARATE_APPROVAL";
 reason:string;
 orderAuthority:false;
 rows:number;
}>;
export function validateHypePriorityExitContract(proof?:HypePriorityExitProof):HypePriorityExitGate{
 const block=(reason:string):HypePriorityExitGate=>({status:"BLOCKED",reason,orderAuthority:false,rows:HYPE_PRIORITY_EXIT_ROWS.length});
 if(!proof)return block("HYPE_PRIORITY_EXIT_CONTRACT_NOT_SIGNED");
 if(!proof.signedExecutionVerified||!proof.ownerProofId||!proof.idempotencyKey)return block("HYPE_PRIORITY_EXIT_OWNER_OR_IDEMPOTENCY_PROOF_MISSING");
 if(!proof.reduceOnly||!proof.stop8Protected||!proof.accountLockVerified||!proof.remainingQuantityReadback||!proof.fillReadback)return block("HYPE_PRIORITY_EXIT_PROTECTIVE_INVARIANT_UNPROVEN");
 return {status:"ELIGIBLE_FOR_SEPARATE_APPROVAL",reason:"HYPE_PRIORITY_EXIT_REQUIRES_SEPARATE_ORDER_ENABLE",orderAuthority:false,rows:HYPE_PRIORITY_EXIT_ROWS.length};
}

