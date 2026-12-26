"use client";

import Link from "next/link";
import { use, useState } from "react";

import { Button, ErrorBanner, linkClass } from "@/components/ui";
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
    <main className="m-auto w-full max-w-100 px-6 py-16 text-center text-[15px]">
      <div aria-hidden="true" className="mb-4 text-5xl">
        🚀
      </div>
      <h1 className="text-2xl font-bold">Hackbot Launchpad</h1>
      <p className="mt-2 mb-8 text-muted">
        Launch AI agents that help with Mozilla engineering work, and follow
        what they do.
      </p>

      {denied && (
        <ErrorBanner>
          Sign-in was denied. Use your @mozilla.com account.
        </ErrorBanner>
      )}
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <Button
        onClick={onGoogle}
        disabled={loading}
        className="flex w-full items-center justify-center gap-2.5"
      >
        <GoogleLogo />
        {loading ? "Redirecting…" : "Continue with Google"}
      </Button>
      <p className="mt-3 text-[13px] text-muted">
        For @mozilla.com accounts only
      </p>

      <p className="mt-8 border-t border-line pt-6 text-sm text-muted">
        New to Hackbot?{" "}
        <Link href="/docs" className={linkClass}>
          Read the docs
        </Link>
      </p>
    </main>
  );
}

function GoogleLogo() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="currentColor"
      className="size-4"
    >
      <path d="M12.48 10.92v3.28h7.84c-.24 1.84-.853 3.187-1.787 4.133-1.147 1.147-2.933 2.4-6.053 2.4-4.827 0-8.6-3.893-8.6-8.72s3.773-8.72 8.6-8.72c2.6 0 4.507 1.027 5.907 2.347l2.307-2.307C18.747 1.44 16.133 0 12.48 0 5.867 0 .307 5.387.307 12s5.56 12 12.173 12c3.573 0 6.267-1.173 8.373-3.36 2.16-2.16 2.84-5.213 2.84-7.667 0-.76-.053-1.467-.173-2.053H12.48z" />
    </svg>
  );
}
