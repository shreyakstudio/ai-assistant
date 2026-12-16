/**
 * Checks the server-side settings when the Next.js server starts
 * (instrumentation.ts), so a missing or invalid setting stops the server
 * with a clear message instead of failing on the first request.
 *
 * Messages name the setting, never its value. No Next.js imports, so it
 * can be unit-tested with Node.
 */

import { backendSecret, BackendTokenConfigError } from "./backend-token";
import { normalizeEmail } from "./staff";

type Env = Record<string, string | undefined>;

// Auth.js encrypts the session cookie with AUTH_SECRET
const MIN_AUTH_SECRET_LENGTH = 32;

/** Every problem with the settings (empty when they are all valid). */
export function findConfigProblems(env: Env = process.env): string[] {
  const problems: string[] = [];

  const authSecret = env.AUTH_SECRET?.trim() ?? "";
  if (!authSecret) {
    problems.push("AUTH_SECRET is missing.");
  } else if (authSecret.length < MIN_AUTH_SECRET_LENGTH) {
    problems.push(`AUTH_SECRET must be at least ${MIN_AUTH_SECRET_LENGTH} characters.`);
  }

  for (const name of ["AUTH_GOOGLE_ID", "AUTH_GOOGLE_SECRET"]) {
    if (!env[name]?.trim()) problems.push(`${name} is missing.`);
  }

  // Same rule as the backend: every entry must be a valid email, so a
  // typo is noticed instead of silently locking someone out
  const entries = (env.STAFF_EMAILS ?? "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);

  if (entries.length === 0) {
    problems.push("STAFF_EMAILS is missing.");
  } else if (entries.some((item) => normalizeEmail(item) === null)) {
    problems.push("STAFF_EMAILS contains an invalid email address.");
  }

  try {
    backendSecret(env);
  } catch (error) {
    problems.push(
      error instanceof BackendTokenConfigError ? error.message : "BACKEND_JWT_SECRET is invalid."
    );
  }

  const backendUrl = env.BACKEND_URL?.trim();
  if (backendUrl) {
    let url: URL | null = null;

    try {
      url = new URL(backendUrl);
    } catch {
      // reported below
    }

    if (!url || !["http:", "https:"].includes(url.protocol)) {
      problems.push("BACKEND_URL must be an http:// or https:// address.");
    } else if (url.username || url.password) {
      problems.push("BACKEND_URL must not contain a username or password.");
    }
  }

  return problems;
}

export class ServerConfigError extends Error {}

/** Throw if any setting is missing or invalid. */
export function assertServerConfig(env: Env = process.env): void {
  const problems = findConfigProblems(env);

  if (problems.length > 0) {
    throw new ServerConfigError(
      `Invalid server configuration:\n- ${problems.join("\n- ")}`
    );
  }
}
