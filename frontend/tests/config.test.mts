// Startup settings check (lib/config.ts). Dummy values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import { assertServerConfig, findConfigProblems, ServerConfigError } from "../lib/config";

const VALID = {
  AUTH_SECRET: "dummy-auth-secret-for-tests-only-0123456789",
  AUTH_GOOGLE_ID: "dummy-client-id",
  AUTH_GOOGLE_SECRET: "dummy-client-secret",
  STAFF_EMAILS: "alice@example.com, Bob@Example.com",
  BACKEND_JWT_SECRET: "dummy-backend-secret-for-tests-only-0123456789",
  BACKEND_URL: "http://127.0.0.1:8000",
};

const without = (name: keyof typeof VALID) => {
  const env: Record<string, string | undefined> = { ...VALID };
  delete env[name];
  return env;
};

test("valid settings pass", () => {
  assert.deepEqual(findConfigProblems(VALID), []);
  assert.doesNotThrow(() => assertServerConfig(VALID));
});

test("BACKEND_URL is optional", () => {
  assert.deepEqual(findConfigProblems(without("BACKEND_URL")), []);
});

test("every required setting is checked", () => {
  for (const name of [
    "AUTH_SECRET",
    "AUTH_GOOGLE_ID",
    "AUTH_GOOGLE_SECRET",
    "STAFF_EMAILS",
    "BACKEND_JWT_SECRET",
  ] as const) {
    const problems = findConfigProblems(without(name));
    assert.equal(problems.length, 1, name);
    assert.match(problems[0], new RegExp(name));
  }
});

test("invalid values are reported", () => {
  const cases: [Partial<typeof VALID>, RegExp][] = [
    [{ AUTH_SECRET: "short" }, /AUTH_SECRET must be at least/],
    [{ STAFF_EMAILS: "alice@example.com, not-an-email" }, /invalid email/],
    [{ STAFF_EMAILS: " , " }, /STAFF_EMAILS is missing/],
    [{ BACKEND_JWT_SECRET: "too-short" }, /BACKEND_JWT_SECRET must be at least/],
    [{ BACKEND_JWT_SECRET: VALID.AUTH_SECRET }, /different from AUTH_SECRET/],
    [{ BACKEND_URL: "not a url" }, /BACKEND_URL must be/],
    [{ BACKEND_URL: "ftp://example.com" }, /BACKEND_URL must be/],
    [{ BACKEND_URL: "https://user:pass@example.com" }, /username or password/],
  ];

  for (const [change, expected] of cases) {
    const problems = findConfigProblems({ ...VALID, ...change });
    assert.equal(problems.length, 1, JSON.stringify(Object.keys(change)));
    assert.match(problems[0], expected);
  }
});

test("errors name the settings but never contain their values", () => {
  const env = {
    ...VALID,
    AUTH_SECRET: "short-secret-value",
    BACKEND_JWT_SECRET: "tiny-secret",
    BACKEND_URL: "https://admin:hunter2@example.com",
  };

  assert.throws(
    () => assertServerConfig(env),
    (error: unknown) =>
      error instanceof ServerConfigError &&
      error.message.includes("AUTH_SECRET") &&
      !error.message.includes("short-secret-value") &&
      !error.message.includes("tiny-secret") &&
      !error.message.includes("hunter2")
  );
});
