/**
 * Auth.js (next-auth v5) configuration: Google sign-in for approved staff.
 *
 * Required server-side environment variables (frontend/.env.local):
 *   AUTH_SECRET         encrypts the session cookie
 *   AUTH_GOOGLE_ID      Google OAuth client ID
 *   AUTH_GOOGLE_SECRET  Google OAuth client secret
 *   STAFF_EMAILS        comma-separated approved staff emails
 */

import NextAuth from "next-auth";
import Google from "next-auth/providers/google";

import { isAllowedGoogleSignIn } from "@/lib/staff";

// A signed-in session lasts at most 8 hours
const SESSION_MAX_AGE_SECONDS = 8 * 60 * 60;

export const { handlers, auth, signIn, signOut } = NextAuth({
  providers: [Google],

  // The session is kept in an encrypted, HttpOnly cookie (no database)
  session: { strategy: "jwt", maxAge: SESSION_MAX_AGE_SECONDS },

  callbacks: {
    // Only verified Google accounts on STAFF_EMAILS may sign in.
    // Returning false shows Auth.js's "Access denied" page.
    signIn({ account, profile }) {
      return isAllowedGoogleSignIn(account?.provider, profile);
    },
  },
});
