// Run with node --test test_editor_requests.mjs. The delayed API never touches the edits file.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("index.html", import.meta.url), "utf8");
const section = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));

function editor() {
  const pending = [], box = { value: "draft", dataset: { key: "a", base: "base" } };
  const S = { key: "a", scene: { texts: { a: { text: "base" } } }, nav: {}, tab: "main",
    flat: ["first", "last"].map(id => ({ id, tab: "main", path: [id] })) };
  const ctx = {
    S, TAG_LABEL: { human: "Edited" }, esc: String, toast() {}, renderScript() {}, renderTree() {},
    isThread: () => true, renderThread() {}, select() {}, setMode() {}, setMusic() {}, loadNav() {},
    info: key => S.scene.texts[key], $: id => id === "#edtext" ? box : id.startsWith("#tree ") ? null : { dataset: {} },
    api: () => new Promise(resolve => pending.push(resolve)),
  };
  vm.runInNewContext(section("async function openScene", "// ----") + section("function renderEditor()", "// ----"), ctx);
  return { ctx, pending, box, S };
}

test("the last selected scene wins even if the first response is slow", async () => {
  const { ctx, pending, S } = editor();
  const first = ctx.openScene(0), last = ctx.openScene(1);
  pending[1]({ texts: {} });
  await last;
  pending[0]({ texts: {} });
  await first;
  assert.equal(S.sceneId, "last");
});

test("a save response leaves newer typing in the box", async () => {
  const { ctx, pending, box, S } = editor();
  const request = ctx.save();
  box.value = "more typing";
  pending[0]({ key: "a", text: "draft", tag: "human" });
  await request;
  assert.equal(S.scene.texts.a.text, "draft");
  assert.equal(box.value, "more typing");
  assert.equal(box.dataset.base, "draft");
});

test("a revert waits for a save of the same line", async () => {
  const { ctx, pending, S, box } = editor();
  const first = ctx.save(), second = ctx.revert();
  assert.equal(pending.length, 1);
  pending[0]({ key: "a", text: "draft", tag: "human" });
  await first;
  pending[1]({ key: "a", text: "base", tag: "human" });
  await second;
  assert.equal(box.value, "base");
  assert.equal(S.scene.texts.a.text, "base");
});

test("revert after navigation cannot reset an unrelated draft", async () => {
  const { ctx, pending, S, box } = editor();
  const request = ctx.revert();
  S.scene = { texts: { b: { text: "other", tag: "human" } } };
  S.key = box.dataset.key = "b";
  box.dataset.base = "other";
  box.value = "unsaved";
  pending[0]({ key: "a", text: "base", tag: "human" });
  await request;
  assert.equal(box.value, "unsaved");
  assert.equal(S.scene.texts.a, undefined);
});
