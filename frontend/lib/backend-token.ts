/**
 * Short-lived tokens for calls from this Next.js server to FastAPI.
 *
 * The claims and limits must match auth.py in the backend:
 *   HS256, iss "support-triage-web", aud "support-triage-api",
 *   sub = staff email, iat = now, exp = iat + 60 seconds.
 *
 * Server-side only. This file has no Next.js imports so it can be
 * unit-tested with Node.
 */

import { SignJWT } from "jose";

import { normalizeEmail } from "./staff";

export const JWT_ALGORITHM = "HS256";
export const JWT_ISSUER = "support-triage-web";
export const JWT_AUDIENCE = "support-triage-api";
export const TOKEN_LIFETIME_SECONDS = 60;
export const MIN_SECRET_BYTES = 32;

export class BackendTokenConfigError extends Error {}

/** Check BACKEND_JWT_SECRET (and that it differs from AUTH_SECRET). */
export function backendSecret(
  env: Record<string, string | undefined> = process.env
): Uint8Array {
  const secret = env.BACKEND_JWT_SECRET ?? "";
  const bytes = new TextEncoder().encode(secret);

  // Messages name the setting, never its value
  if (!secret.trim()) {
    throw new BackendTokenConfigError("BACKEND_JWT_SECRET is missing.");
  }

  if (bytes.length < MIN_SECRET_BYTES) {
    throw new BackendTokenConfigError(
      `BACKEND_JWT_SECRET must be at least ${MIN_SECRET_BYTES} bytes.`
    );
  }

  if (env.AUTH_SECRET && env.AUTH_SECRET === secret) {
    throw new BackendTokenConfigError(
      "BACKEND_JWT_SECRET must be different from AUTH_SECRET."
    );
  }

  return bytes;
}

/** Sign a new 60-second token for one request to the backend. */
export async function signBackendToken(
  email: string,
  secret: Uint8Array,
  now: number = Math.floor(Date.now() / 1000)
): Promise<string> {
  const subject = normalizeEmail(email);

  if (!subject) {
    throw new Error("Cannot create a backend token for an invalid email.");
  }

  return new SignJWT({})
    .setProtectedHeader({ alg: JWT_ALGORITHM, typ: "JWT" })
    .setSubject(subject)
    .setIssuer(JWT_ISSUER)
    .setAudience(JWT_AUDIENCE)
    .setIssuedAt(now)
    .setExpirationTime(now + TOKEN_LIFETIME_SECONDS)
    .setJti(crypto.randomUUID())
    .sign(secret);
}
