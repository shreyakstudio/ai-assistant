// The main page. Rendered on the server so the session and the
// STAFF_EMAILS allowlist are checked before any app code is sent.

import { redirect } from "next/navigation";

import { auth, signOut } from "@/auth";
import { isStaffEmail, normalizeEmail } from "@/lib/staff";

import { Wordmark, buttonPrimary } from "./components/ui";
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
      <main className="flex min-h-dvh items-center justify-center bg-ivory px-5 py-12">
        <div className="w-full max-w-md rounded-3xl border border-sand/80 bg-white p-8 shadow-soft sm:p-10">
          <Wordmark />
          <p className="mt-8 text-xs font-medium uppercase tracking-[0.1em] text-stone">
            Support for Sakhi AI
          </p>
          <h1 className="mt-2 font-serif text-[1.7rem] leading-tight text-ink">Not authorized</h1>
          <p className="mt-3 text-[15px] leading-7 text-ink-soft">
            This account is not approved to use the support triage tool.
          </p>
          <form action={signOutAction} className="mt-8">
            <button type="submit" className={`${buttonPrimary} px-5 py-2.5 text-sm`}>
              Sign out
            </button>
          </form>
        </div>
      </main>
    );
  }

  return <TriageApp email={email} signOutAction={signOutAction} />;
}
