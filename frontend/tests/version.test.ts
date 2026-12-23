import assert from "node:assert/strict";
import test from "node:test";
import { Version } from "../src/lib/version.ts";

test("an outdated page reloads itself, but not while somebody looks at it or has typed something", () => {
  const fields = [{ value: "" }],
    kept = new Map<string, string>();
  Object.assign(globalThis, {
    document: { querySelectorAll: () => fields },
    sessionStorage: { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => kept.set(k, v) },
  });
  let reloads = 0;
  const page = new Version(() => reloads++);
  page.serves("a");
  page.audience(false);
  page.serves("a");
  page.serves(undefined);
  assert.equal(reloads, 0, "a reconnect to the same version, or to a server that does not say");
  page.audience(true);
  page.serves("b");
  assert.equal(reloads, 0, "not under anybody's hands");
  fields[0]!.value = "half a mess";
  page.audience(false);
  assert.equal(reloads, 0, "not with a message half written");
  fields[0]!.value = "";
  page.audience(true);
  page.audience(false);
  assert.equal(reloads, 1);
  const again = new Version(() => reloads++);
  again.serves("b");
  again.audience(false);
  again.serves("a");
  assert.equal(reloads, 1, "two servers in the middle of a deploy do not send it back and forth");
});
