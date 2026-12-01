import assert from "node:assert/strict";
import { test } from "node:test";
import { browseState, lastConversation, rememberConversation } from "../src/lib/conversations.ts";

test("preserves the original local conversation namespace and keeps selection separate", (t) => {
  const values = new Map([
    ["productbrain.settings.v2", JSON.stringify({workspace:"Local workspace", mode:"temporal_graph"})],
    ["productbrain.chat.v2:local", JSON.stringify([{id:"original", title:"Existing conversation"}])],
  ]);
  const previous = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis,"localStorage", {configurable:true, value:{
    getItem:key => values.get(key) ?? null,
    setItem:(key,value) => values.set(key,value),
  }});
  t.after(() => {
    if (previous) Object.defineProperty(globalThis,"localStorage",previous);
    else delete globalThis.localStorage;
  });
  const existing = browseState();
  assert.equal(existing.storageKey, "productbrain.chat.v2:local");
  assert.deepEqual(existing.sessions, [{id:"original", title:"Existing conversation"}]);
  rememberConversation(existing.storageKey,"original");
  assert.equal(lastConversation(existing.storageKey),"original");
  values.set("productbrain.settings.v2",JSON.stringify({workspace:"Another workspace"}));
  assert.deepEqual(browseState().sessions,[]);
  assert.equal(lastConversation(browseState().storageKey),null);
});
