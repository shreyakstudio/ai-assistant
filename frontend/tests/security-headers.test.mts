// Security headers set for every page and route (next.config.ts).
import assert from "node:assert/strict";
import { test } from "node:test";

import nextConfig, { securityHeaders } from "../next.config";

const header = (name: string) =>
  securityHeaders.find((item) => item.key.toLowerCase() === name.toLowerCase())?.value;

test("headers apply to every path", async () => {
  const rules = await nextConfig.headers!();
  assert.equal(rules.length, 1);
  assert.equal(rules[0].source, "/:path*");
  assert.deepEqual(rules[0].headers, securityHeaders);
});

test("the app cannot be framed (clickjacking)", () => {
  assert.equal(header("X-Frame-Options"), "DENY");
  assert.match(header("Content-Security-Policy")!, /frame-ancestors 'none'/);
});

test("essential headers are present", () => {
  assert.equal(header("X-Content-Type-Options"), "nosniff");
  assert.equal(header("Referrer-Policy"), "strict-origin-when-cross-origin");
  assert.match(header("Strict-Transport-Security")!, /max-age=\d+/);
  assert.match(header("Permissions-Policy")!, /camera=\(\)/);
  assert.equal(nextConfig.poweredByHeader, false);
});

test("the content security policy is restrictive", () => {
  const csp = header("Content-Security-Policy")!;

  assert.match(csp, /default-src 'self'/);
  assert.match(csp, /object-src 'none'/);
  assert.match(csp, /base-uri 'self'/);
  // The browser only talks to this app (the backend is called server-side)
  assert.match(csp, /connect-src 'self'(;|$)/);
  // Google sign-in: the sign-in form is redirected to Google
  assert.match(csp, /form-action 'self' https:\/\/accounts\.google\.com/);
  // eval is only allowed by the development server
  assert.doesNotMatch(csp, /unsafe-eval/);
});
