// Sign-in allowlist rules (lib/staff.ts). Uses a dummy allowlist only.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  isAllowedGoogleSignIn,
  isStaffEmail,
  normalizeEmail,
  parseStaffEmails,
} from "../lib/staff";

const ALLOWLIST = "alice@example.com, Bob@Example.com ,not-an-email,";

test("emails are trimmed and lowercased; invalid ones are null", () => {
  assert.equal(normalizeEmail("  Alice@Example.COM "), "alice@example.com");
  assert.equal(normalizeEmail("not-an-email"), null);
  assert.equal(normalizeEmail(""), null);
  assert.equal(normalizeEmail(undefined), null);
  assert.equal(normalizeEmail(42), null);
  assert.equal(normalizeEmail(`${"a".repeat(320)}@example.com`), null);
});

test("the allowlist ignores invalid and empty entries", () => {
  assert.deepEqual(
    [...parseStaffEmails(ALLOWLIST)].sort(),
    ["alice@example.com", "bob@example.com"]
  );
  assert.equal(parseStaffEmails(undefined).size, 0);
});

test("only emails on the allowlist are staff, in any letter case", () => {
  assert.equal(isStaffEmail("ALICE@example.com", ALLOWLIST), true);
  assert.equal(isStaffEmail("bob@example.com", ALLOWLIST), true);
  assert.equal(isStaffEmail("carol@example.com", ALLOWLIST), false);
  assert.equal(isStaffEmail("not-an-email", ALLOWLIST), false);
  assert.equal(isStaffEmail(null, ALLOWLIST), false);
});

test("an empty or missing allowlist lets nobody in", () => {
  assert.equal(isStaffEmail("alice@example.com", ""), false);
  assert.equal(isStaffEmail("alice@example.com", undefined), false);
});

test("sign-in is allowed for a verified Google account on the allowlist", () => {
  assert.equal(
    isAllowedGoogleSignIn(
      "google",
      { email: "Alice@Example.com", email_verified: true },
      ALLOWLIST
    ),
    true
  );
});

test("sign-in is refused for an email not on the allowlist", () => {
  assert.equal(
    isAllowedGoogleSignIn(
      "google",
      { email: "carol@example.com", email_verified: true },
      ALLOWLIST
    ),
    false
  );
});

test("sign-in is refused unless Google has verified the email", () => {
  for (const email_verified of [false, undefined, "true", 1, null]) {
    assert.equal(
      isAllowedGoogleSignIn("google", { email: "alice@example.com", email_verified }, ALLOWLIST),
      false,
      `email_verified=${String(email_verified)}`
    );
  }
});

test("sign-in is refused for other providers or a missing profile", () => {
  const profile = { email: "alice@example.com", email_verified: true };

  assert.equal(isAllowedGoogleSignIn("github", profile, ALLOWLIST), false);
  assert.equal(isAllowedGoogleSignIn("credentials", profile, ALLOWLIST), false);
  assert.equal(isAllowedGoogleSignIn(undefined, profile, ALLOWLIST), false);
  assert.equal(isAllowedGoogleSignIn("google", undefined, ALLOWLIST), false);
  assert.equal(isAllowedGoogleSignIn("google", { email_verified: true }, ALLOWLIST), false);
});

test("the allowlist is read from STAFF_EMAILS by default", () => {
  const saved = process.env.STAFF_EMAILS;

  try {
    process.env.STAFF_EMAILS = "alice@example.com";
    assert.equal(isStaffEmail("alice@example.com"), true);
    assert.equal(isStaffEmail("bob@example.com"), false);

    // Removing someone takes effect on the next check
    process.env.STAFF_EMAILS = "";
    assert.equal(isStaffEmail("alice@example.com"), false);
  } finally {
    if (saved === undefined) delete process.env.STAFF_EMAILS;
    else process.env.STAFF_EMAILS = saved;
  }
});
