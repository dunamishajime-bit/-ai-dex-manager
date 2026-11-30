import {test} from "node:test";
import assert from "node:assert/strict";
import {H48NativeStop8Coordinator} from "../lib/hype-h48-native-stop8-coordinator";
import {H48ConnectedCoordinatorCandidate} from "../scripts/research/gpt02-h48-connected-coordinator";
import {evaluateH48SizingDdCandidate as nativeSizing} from "../lib/hype-h48-entry-sizing-dd-candidate";
import {evaluateH48SizingDdCandidate as researchSizing} from "../scripts/research/gpt02-h48-entry-sizing-dd-candidate";
test("research compatibility exports cannot diverge from canonical native candidate",()=>{
 assert.equal(H48ConnectedCoordinatorCandidate,H48NativeStop8Coordinator);
 assert.equal(researchSizing,nativeSizing);
});
