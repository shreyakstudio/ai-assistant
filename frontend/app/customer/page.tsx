// Customer complaint screen (demonstration). Protected like the staff
// dashboard: a signed-in session on STAFF_EMAILS is required, checked here
// on the server and again by /api/backend/complaint and the backend.

import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { auth } from "@/auth";
import { isStaffEmail, normalizeEmail } from "@/lib/staff";

import { Wordmark } from "../components/ui";
import ComplaintForm from "./complaint-form";

export const metadata: Metadata = {
  title: "How can we help you? · Sakhi AI",
};

export default async function CustomerPage() {
  const session = await auth();
  const email = normalizeEmail(session?.user?.email);

  if (!email) {
    redirect("/api/auth/signin?callbackUrl=%2Fcustomer");
  }

  // The main page shows "Not authorized" with a sign-out button
  if (!isStaffEmail(email)) {
    redirect("/");
  }

  return (
    <main className="flex min-h-dvh justify-center bg-ivory px-5 py-10 sm:py-16">
      <div className="w-full max-w-xl">
        <Wordmark />
        <ComplaintForm />
      </div>
    </main>
  );
}
