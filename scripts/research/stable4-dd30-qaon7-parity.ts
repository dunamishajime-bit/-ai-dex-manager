import {mkdir, writeFile} from "node:fs/promises";
import {join} from "node:path";
import {replayQaon7ResearchEvidence} from "../../lib/disdex-q102-qaon7-evidence-replay";

const outputRoot = process.env.DISDEX_AI_OUTPUT_ROOT || "C:/Users/dis/Desktop/DisDex_AI_Files";
const parityPath = process.env.DISDEX_QAON7_PARITY_PATH || "docs/research/stable4-dd30-integration/qaon7-native-observation/native-close-only-parity.json";
const tapePath = process.env.DISDEX_QAON7_TAPE_PATH || "docs/research/stable4-dd30-integration/qaon7-native-observation/annual/candidate-tape.json.gz";

async function main() {
  const result = await replayQaon7ResearchEvidence({parityPath, tapePath, now: Date.parse("2026-01-01T00:00:00.000Z")});
  const dir = join(outputRoot, "01_BT_Research", "2026-12-01_stable4-dd30-native-engine-contract");
  await mkdir(dir, {recursive: true});
  await writeFile(join(dir, "qaon7-real-data-parity.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  console.log(JSON.stringify({status: "PASS", schema: result.schema, evidence: result.evidence, orderAuthority: false, output: join(dir, "qaon7-real-data-parity.json")}));
}

main().catch((error) => { console.error(JSON.stringify({status: "FAIL", message: error instanceof Error ? error.message : String(error), orderAuthority: false})); process.exitCode = 1; });
