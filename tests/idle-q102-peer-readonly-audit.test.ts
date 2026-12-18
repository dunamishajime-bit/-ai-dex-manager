import assert from "node:assert/strict";
import test from "node:test";
import { idlePeerReadonlyFetch } from "../scripts/disdex-idle-q102-peer-readonly-audit";

const host = "https://fapi.asterdex.com";
test("the cutover evidence transport can perform only the three approved venue GETs", async () => {
    const reads: string[] = [];
    const checked = idlePeerReadonlyFetch(async (url, init) => {
        reads.push(String(url));
        assert.equal(init?.redirect, "error");
        return new Response("{}");
    });
    for (const suffix of ["time", "positionRisk", "openOrders"]) await checked(host + "/fapi/v3/" + suffix);
    for (const [url, method] of [[host + "/fapi/v3/openOrders", "POST"], [host + "/fapi/v3/order", "GET"],
        [host + "/fapi/v3/openOrders", "DELETE"], ["https://untrusted.example/fapi/v3/openOrders", "GET"]]) {
        await assert.rejects(checked(url, { method }), /IDLE_Q102_PEER_READONLY_HTTP_REQUIRED/);
    }
    assert.equal(reads.length, 3);
});
