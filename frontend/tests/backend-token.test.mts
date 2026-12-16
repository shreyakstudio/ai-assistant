// Backend token signing (lib/backend-token.ts). Dummy secrets only.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { decodeProtectedHeader, jwtVerify } from "jose";

import {
  backendSecret,
  BackendTokenConfigError,
  JWT_AUDIENCE,
  JWT_ISSUER,
  signBackendToken,
} from "../lib/backend-token";

const TEST_SECRET = "test-backend-secret-for-unit-tests-only-0123456789";
const OTHER_SECRET = "another-dummy-secret-that-must-not-verify-0123456789";
const key = (value: string) => new TextEncoder().encode(value);

const verifyOptions = {
  algorithms: ["HS256"],
  issuer: JWT_ISSUER,
  audience: JWT_AUDIENCE,
  requiredClaims: ["sub", "iss", "aud", "iat", "exp"],
};

test("a token has the expected claims and expires after 60 seconds", async () => {
  const now = Math.floor(Date.now() / 1000);
  const token = await signBackendToken(" Alice@Example.com ", key(TEST_SECRET), now);

  const { payload } = await jwtVerify(token, key(TEST_SECRET), verifyOptions);

  assert.equal(payload.sub, "alice@example.com");
  assert.equal(payload.iss, "support-triage-web");
  assert.equal(payload.aud, "support-triage-api");
  assert.equal(payload.iat, now);
  assert.equal(payload.exp, now + 60);
  assert.equal(typeof payload.jti, "string");
  assert.deepEqual(decodeProtectedHeader(token), { alg: "HS256", typ: "JWT" });
});

test("every token is unique", async () => {
  const now = Math.floor(Date.now() / 1000);
  const a = await signBackendToken("alice@example.com", key(TEST_SECRET), now);
  const b = await signBackendToken("alice@example.com", key(TEST_SECRET), now);
  assert.notEqual(a, b);
});

test("a token signed with another secret does not verify", async () => {
  const token = await signBackendToken("alice@example.com", key(OTHER_SECRET));
  await assert.rejects(jwtVerify(token, key(TEST_SECRET), verifyOptions));
});

test("an expired token does not verify", async () => {
  const longAgo = Math.floor(Date.now() / 1000) - 3600;
  const token = await signBackendToken("alice@example.com", key(TEST_SECRET), longAgo);
  await assert.rejects(jwtVerify(token, key(TEST_SECRET), verifyOptions), {
    code: "ERR_JWT_EXPIRED",
  });
});

test("no token is made for an invalid email", async () => {
  for (const email of ["", "not-an-email", "a@b"]) {
    await assert.rejects(signBackendToken(email, key(TEST_SECRET)));
  }
});

test("BACKEND_JWT_SECRET must be set, long enough and not AUTH_SECRET", () => {
  assert.deepEqual(
    backendSecret({ BACKEND_JWT_SECRET: TEST_SECRET }),
    key(TEST_SECRET)
  );

  const bad: Record<string, string | undefined>[] = [
    {},
    { BACKEND_JWT_SECRET: "" },
    { BACKEND_JWT_SECRET: "   " },
    { BACKEND_JWT_SECRET: "too-short-secret" },
    { BACKEND_JWT_SECRET: TEST_SECRET, AUTH_SECRET: TEST_SECRET },
  ];

  for (const env of bad) {
    assert.throws(
      () => backendSecret(env),
      (error: unknown) =>
        error instanceof BackendTokenConfigError &&
        // Error messages never contain the secret
        !error.message.includes(TEST_SECRET) &&
        !error.message.includes("too-short-secret")
    );
  }
});

// Cross-check with the real backend code: a token made here must be
// accepted by auth.verify_token in FastAPI, and a tampered one refused.
const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const python =
  process.env.BACKEND_PYTHON ??
  [path.join(repoRoot, "venv/bin/python"), path.join(repoRoot, ".venv/bin/python")].find(
    (candidate) => existsSync(candidate)
  );

const pythonCheck = python
  ? spawnSync(python, ["-c", "import jwt"], { cwd: repoRoot })
  : null;

test(
  "the FastAPI backend accepts tokens made by this helper",
  { skip: pythonCheck?.status === 0 ? false : "backend Python with PyJWT not found" },
  async () => {
    const good = await signBackendToken("Alice@Example.com", key(TEST_SECRET));
    const otherSecret = await signBackendToken("alice@example.com", key(OTHER_SECRET));
    const notStaff = await signBackendToken("carol@example.com", key(TEST_SECRET));

    const script = `
import json, sys
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import auth
settings = auth.AuthSettings(
    jwt_secret=sys.argv[1], staff_emails=frozenset({"alice@example.com"})
)
results = []
for token in sys.argv[2:]:
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    try:
        results.append(auth.get_current_staff_email(credentials, settings))
    except HTTPException as error:
        results.append(error.status_code)
print(json.dumps(results))
`;

    const run = spawnSync(
      python!,
      ["-c", script, TEST_SECRET, good, otherSecret, notStaff],
      { cwd: repoRoot, encoding: "utf8" }
    );

    assert.equal(run.status, 0, run.stderr);

    // Signed with the right secret, for an approved email: accepted
    // Signed with another secret: 401
    // Valid signature but not on STAFF_EMAILS: 403
    assert.deepEqual(JSON.parse(run.stdout), ["alice@example.com", 401, 403]);
  }
);
