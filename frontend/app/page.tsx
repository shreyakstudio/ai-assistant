// The main page. Rendered on the server so the session and the
// STAFF_EMAILS allowlist are checked before any app code is sent.

import { redirect } from "next/navigation";

import { auth, signOut } from "@/auth";
import { isStaffEmail, normalizeEmail } from "@/lib/staff";

import TriageApp from "./triage-app";

async function signOutAction() {
  "use server";
  await signOut({ redirectTo: "/" });
}

export default async function Home() {
  const session = await auth();
  const email = normalizeEmail(session?.user?.email);

  if (!email) {
    redirect("/api/auth/signin?callbackUrl=%2F");
  }

  // Someone removed from STAFF_EMAILS after signing in
  if (!isStaffEmail(email)) {
    return (
      <main className="min-h-screen bg-linear-to-b from-violet-50 via-slate-50 to-slate-50 px-4 py-8">
        <div className="mx-auto max-w-xl rounded-2xl border border-violet-100 bg-white p-8 shadow-sm">
          <p className="text-sm font-medium text-violet-700">Support for Sakhi AI</p>
          <h1 className="mt-1 text-2xl font-semibold text-slate-900">Not authorized</h1>
          <p className="mt-4 text-slate-600">
            This account is not approved to use the support triage tool.
          </p>
          <form action={signOutAction} className="mt-6">
            <button
              type="submit"
              className="rounded-lg bg-violet-600 px-4 py-2 font-medium text-white transition hover:bg-violet-700"
            >
              Sign out
            </button>
          </form>
        </div>
      </main>
    );
  }

  return <TriageApp email={email} signOutAction={signOutAction} />;
}
