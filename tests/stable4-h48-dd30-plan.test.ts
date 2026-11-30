import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { INTEGRATED_PRODUCTION_RISK_POLICY } from "../config/integratedProductionRiskPolicy";

const plan = JSON.parse(readFileSync(new URL("../config/disdex-stable4-dd30-hype-h48-order-enable-plan.json", import.meta.url), "utf8")) as {
  economics: {
    cryptoGrossCap: number;
    stockGrossCap: number;
    totalGrossCap: number;
    hypeGrossCap: number;
    v4NewEntryDrawdownHoldPct: number;
    sharedCryptoDailyLossPct: number;
  };
  h48: {
    residentStopRequired: boolean;
    residentTakeProfitRequired: boolean;
  };
};

test("H48 DD30 plan binds to the adopted gross, DD, risk, and STOP8 contracts", () => {
  assert.equal(plan.economics.cryptoGrossCap, INTEGRATED_PRODUCTION_RISK_POLICY.cryptoGrossCap);
  assert.equal(plan.economics.stockGrossCap, INTEGRATED_PRODUCTION_RISK_POLICY.stockGrossCap);
  assert.equal(plan.economics.totalGrossCap, INTEGRATED_PRODUCTION_RISK_POLICY.totalGrossCap);
  assert.equal(plan.economics.hypeGrossCap, 1.5);
  assert.equal(plan.economics.v4NewEntryDrawdownHoldPct, 30);
  assert.equal(plan.economics.sharedCryptoDailyLossPct, 7.5);
  assert.equal(plan.h48.residentStopRequired, true);
  assert.equal(plan.h48.residentTakeProfitRequired, false);
});

