"use client";

import { use, useState } from "react";

import { Button, ErrorBanner, Panel } from "@/components/ui";
import { signIn } from "@/lib/auth-client";

type LoginPageProps = {
  searchParams: Promise<{
    callbackURL?: string | string[];
    error?: string | string[];
  }>;
};

export default function LoginPage({ searchParams }: LoginPageProps) {
  const params = use(searchParams);
  const callbackURL =
    typeof params.callbackURL === "string" ? params.callbackURL : "/";
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onGoogle() {
    setError(null);
    setLoading(true);

    // Keep the target across a denied sign-in so a retry still lands on it.
    const errorParams = new URLSearchParams({ error: "denied", callbackURL });

    try {
      await signIn.social({
        provider: "google",
        callbackURL,
        errorCallbackURL: `/login?${errorParams.toString()}`,
      });
    } catch (err) {
      setError((err as Error).message);
      setLoading(false);
    }
  }

  const denied = params.error === "denied";

  return (
    <main className="mx-auto my-16 w-full max-w-105 text-[15px]">
      <Panel title="Sign in">
        <p className="mb-4 text-muted">
          Hackbot Launchpad is restricted to <strong>@mozilla.com</strong>{" "}
          Google accounts.
        </p>
        {denied && (
          <ErrorBanner>
            Sign-in was denied. Use your @mozilla.com account.
          </ErrorBanner>
        )}
        {error && <ErrorBanner>{error}</ErrorBanner>}
        <Button onClick={onGoogle} disabled={loading} className="w-full">
          {loading ? "Redirecting…" : "Continue with Google"}
        </Button>
      </Panel>
    </main>
  );
}
