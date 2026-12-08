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
      <main className="mx-auto max-w-xl p-8">
        <h1 className="text-2xl font-bold">Not authorized</h1>
        <p className="mt-4">This account is not approved to use the support triage tool.</p>
        <form action={signOutAction} className="mt-6">
          <button type="submit" className="rounded bg-black px-4 py-2 text-white">
            Sign out
          </button>
        </form>
      </main>
    );
  }

  return <TriageApp email={email} signOutAction={signOutAction} />;
}
