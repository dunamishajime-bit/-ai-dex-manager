import {createHash} from "node:crypto";

export const V4_SCOPED_PUBLICATION_KEYS = ["routeSourceParity","v4ExecutionTests","establishedAsterOrders",
  "signedAsterAccount","sharedRiskAndPeers","refreshCommit","refreshLease","time37","certificate"] as const;
export type V4ScopedPublicationKey = (typeof V4_SCOPED_PUBLICATION_KEYS)[number];
export type V4PublicationPredecessors = Readonly<Record<V4ScopedPublicationKey,string|null>>;
type Artifact = Readonly<{key:string;previousSha256:string|null;value:Buffer}>;
type PublishedSnapshot = Readonly<{key:string;previous:Buffer|null;nextSha256:string}>;
type IO = {
  read(key:string):Promise<Buffer|null>;
  replace(key:string,value:Buffer|null):Promise<void>;
  journal(snapshot:readonly PublishedSnapshot[]):Promise<void>;
};
const digest = (bytes:Buffer|null) => bytes === null ? null : createHash("sha256").update(bytes).digest("hex");

export function validateV4PublicationPredecessors(value:unknown):V4PublicationPredecessors {
  const record = value as Record<string,unknown> | undefined;
  if (!record || typeof record !== "object" || Array.isArray(record)
      || Object.keys(record).length !== V4_SCOPED_PUBLICATION_KEYS.length
      || !V4_SCOPED_PUBLICATION_KEYS.every(key => record[key] === null || (typeof record[key] === "string" && /^[a-f0-9]{64}$/.test(record[key])))) {
    throw Error("V4_SCOPED_PUBLICATION_PREDECESSORS_INVALID");
  }
  return record as V4PublicationPredecessors;
}

/** Caller holds the account/issuance locks and supplies only canonical Root paths. */
export async function commitV4ScopedProofs(artifacts:readonly Artifact[],io:IO,verifyReadback:()=>Promise<void>) {
  if (artifacts.at(-1)?.key !== "certificate" || new Set(artifacts.map(item => item.key)).size !== artifacts.length) {
    throw Error("V4_SCOPED_PUBLICATION_ARTIFACT_ORDER");
  }
  const previous = new Map<string,Buffer|null>();
  for (const artifact of artifacts) {
    const original = await io.read(artifact.key);
    if (digest(original) !== artifact.previousSha256) throw Error("V4_SCOPED_PUBLICATION_PREDECESSOR_MISMATCH");
    previous.set(artifact.key,original);
  }
  await io.journal(artifacts.map(({key,value}) => ({key,previous:previous.get(key) ?? null,nextSha256:digest(value)!})));
  const attempted:Artifact[] = [];
  try {
    for (const artifact of artifacts) {
      if (digest(await io.read(artifact.key)) !== artifact.previousSha256) throw Error("V4_SCOPED_PUBLICATION_PREDECESSOR_MISMATCH");
      attempted.push(artifact);
      await io.replace(artifact.key,artifact.value);
      if (digest(await io.read(artifact.key)) !== digest(artifact.value)) throw Error("V4_SCOPED_PUBLICATION_READBACK_MISMATCH");
    }
    await verifyReadback();
  } catch (error) {
    let conflict = false;
    for (const {key,value,previousSha256} of attempted.reverse()) {
      try {
        const observed = digest(await io.read(key));
        if (observed === previousSha256) continue;
        if (observed !== digest(value)) { conflict = true; continue; }
        await io.replace(key,previous.get(key) ?? null);
        if (digest(await io.read(key)) !== previousSha256) conflict = true;
      } catch { conflict = true; }
    }
    if (conflict) throw Error("V4_SCOPED_PUBLICATION_ROLLBACK_CONFLICT",{cause:error});
    throw error;
  }
}
