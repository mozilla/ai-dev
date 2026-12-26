"use client";

import { useRouter } from "next/navigation";

import { signOut, useSession } from "@/lib/auth-client";
import { Button } from "./ui";

export function UserMenu() {
  const router = useRouter();
  const { data: session, isPending } = useSession();

  if (isPending || !session?.user) {
    return null;
  }

  async function onSignOut() {
    await signOut();
    router.push("/login");
    router.refresh();
  }

  return (
    <div className="flex items-center gap-3">
      <span className="text-[13px] text-muted">{session.user.email}</span>
      <Button variant="secondary" onClick={onSignOut}>
        Sign out
      </Button>
    </div>
  );
}
