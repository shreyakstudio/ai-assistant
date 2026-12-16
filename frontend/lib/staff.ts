/**
 * Staff allowlist rules (server-side only: STAFF_EMAILS is never sent to
 * the browser because it has no NEXT_PUBLIC_ prefix).
 *
 * This file has no Next.js imports so it can be unit-tested with Node.
 * The email rules match email_utils.py in the backend.
 */

const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const MAX_EMAIL_LENGTH = 320;

/** Trim and lowercase an email. Returns null if it is not valid. */
export function normalizeEmail(value: unknown): string | null {
  if (typeof value !== "string") return null;

  const email = value.trim().toLowerCase();

  if (email.length > MAX_EMAIL_LENGTH || !EMAIL_PATTERN.test(email)) {
    return null;
  }

  return email;
}

/**
 * STAFF_EMAILS is a comma-separated list of approved staff emails.
 * Invalid entries are ignored here (the backend refuses to start if the
 * list contains one), so a typo can never grant access.
 */
export function parseStaffEmails(raw: string | undefined): Set<string> {
  const emails = new Set<string>();

  for (const item of (raw ?? "").split(",")) {
    const email = normalizeEmail(item);
    if (email) emails.add(email);
  }

  return emails;
}

/** Is this email on the allowlist? Reads STAFF_EMAILS on every call. */
export function isStaffEmail(
  email: unknown,
  rawAllowlist: string | undefined = process.env.STAFF_EMAILS
): boolean {
  const normalized = normalizeEmail(email);
  return normalized !== null && parseStaffEmails(rawAllowlist).has(normalized);
}

/**
 * The Auth.js signIn rule: only Google accounts whose email Google has
 * verified, and only emails on the allowlist. The email comes from
 * Google's signed profile, never from anything the browser sends.
 */
export function isAllowedGoogleSignIn(
  provider: string | undefined,
  profile: { email?: unknown; email_verified?: unknown } | undefined,
  rawAllowlist: string | undefined = process.env.STAFF_EMAILS
): boolean {
  return (
    provider === "google" &&
    profile?.email_verified === true &&
    isStaffEmail(profile.email, rawAllowlist)
  );
}
