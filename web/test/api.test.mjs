import assert from "node:assert/strict";
import { test } from "node:test";
import { api, citationHref } from "../src/lib/api.ts";

test("immutable citation links encode the server version and span", () => {
  assert.equal(citationHref({source_version_id:"a/b", span_id:"line 2"}), "/sources/a%2Fb?span=line%202");
});

test("request preserves body and cancellation signal", async (t) => {
  const signal = new AbortController().signal;
  t.mock.method(globalThis,"fetch", async (path, options) => {
    assert.equal(path,"/api/v4/context");
    assert.equal(options.method,"POST");
    assert.equal(options.signal,signal);
    assert.deepEqual(JSON.parse(options.body),{question:"What changed?"});
    return Response.json({evidence:[]});
  });
  assert.deepEqual(await api("api/v4/context",{body:{question:"What changed?"},signal}),{evidence:[]});
});

test("reads a typed server error and reports an invalid response", async (t) => {
  const fetch = t.mock.method(globalThis,"fetch", async () => Response.json({error:{message:"Forbidden"}},{status:403}));
  await assert.rejects(api("/api/v4/models"), {message:"Forbidden",status:403});
  fetch.mock.mockImplementation(async () => new Response("not JSON",{status:500}));
  await assert.rejects(api("/api/v4/models"), {message:"The server did not return JSON.",status:500});
});
