import test from "node:test";
import assert from "node:assert/strict";
import {validatePrefetchedP91} from "../lib/pengu-adopted-p91";

const hour = Math.floor(1800000000000 / 3600000) * 3600000;
const input = {signalTs: hour, asof: hour + 300000} as Parameters<typeof validatePrefetchedP91>[0];

test("uses a prefetched confirmed bar only during its original decision window", () => {
  assert.deepEqual(validatePrefetchedP91(input, hour + 600000), input);
  assert.equal(validatePrefetchedP91(input, hour + 299999), undefined);
  assert.equal(validatePrefetchedP91(input, hour + 900001), undefined);
  assert.equal(validatePrefetchedP91({...input!, asof: hour + 299999}, hour + 600000), undefined);
  assert.equal(validatePrefetchedP91(undefined, hour + 600000), undefined);
});
