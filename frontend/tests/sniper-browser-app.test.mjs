import test from "node:test";
import assert from "node:assert/strict";
import { mountSniperBrowserApp } from "../sniper-browser-app.js";

test("browser entrypoint renders a password-only login gate", () => {
  const handlers = {};
  const root = {
    innerHTML: "",
    querySelector(selector) {
      if (selector === "#sniper-login-form") return { addEventListener: (name, fn) => { handlers[name] = fn; } };
      return null;
    },
    replaceChildren() {},
  };
  const app = mountSniperBrowserApp({ root, fetchImpl: async () => { throw new Error("must not fetch before submit"); } });
  assert.match(root.innerHTML, /type="password"/);
  assert.match(root.innerHTML, /Sign in/);
  assert.doesNotMatch(root.innerHTML, /SNIPER_API_TOKEN|Bearer /);
  app.unmount();
});
