// Run with node --test test_model_loading.mjs. Hold requests open to reproduce fast switches.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("web/app.js", import.meta.url), "utf8");
const open = source.slice(source.indexOf("async function openModel"), source.indexOf("function renderPatches"));

function viewer() {
  const pending = [], empty = { style: {} };
  const ctx = {
    state: { catalog: { models: [{ key: "a" }, { key: "b" }] } },
    location: {}, document: { querySelectorAll: () => [] }, $: () => empty,
    gl: {}, resize() {}, L2DModel: {},
    fetch: () => new Promise(resolve => pending.push((info, ok = false) => resolve({ ok, json: () => info }))),
  };
  vm.runInNewContext(open, ctx);
  return { ctx, pending, empty };
}

test("an old A response cannot overwrite a later A after A-B-A", async () => {
  const { ctx, pending, empty } = viewer();
  const requests = ["a", "b", "a"].map(key => ctx.openModel(key));
  pending[2]({ error: "new" });
  await requests[2];
  pending[1]({ error: "different" });
  pending[0]({ error: "old" });
  await Promise.all(requests);
  assert.equal(empty.textContent, "Error: new");
});

test("a failed backdrop releases its model and keeps the previous model alive", async () => {
  const { ctx, pending } = viewer();
  let freed = 0;
  const previous = ctx.state.model = {};
  ctx.L2DModel.load = async () => ({
    loadBackdrop() { throw Error("missing"); }, release() { freed++; },
  });
  const request = ctx.openModel("a");
  pending[0]({ backdrop: "image" }, true);
  await request;
  assert.equal(freed, 1);
  assert.equal(ctx.state.model, previous);
});
