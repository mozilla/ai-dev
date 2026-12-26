import Link from "next/link";

import { UserMenu } from "@/components/UserMenu";

export default function ConsoleLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <>
      <header className="mb-8 border-b border-line bg-panel">
        <div className="mx-auto flex max-w-240 items-center gap-3 px-6 py-4">
          <Link href="/" className="text-lg font-bold hover:underline">
            🚀 Hackbot Launchpad
          </Link>
          <nav className="ml-2 flex gap-1">
            <Link
              href="/docs"
              className="rounded-md px-2.5 py-1 text-sm font-medium text-muted transition-colors hover:bg-raised hover:text-fg"
            >
              Docs
            </Link>
          </nav>
          <div className="ml-auto">
            <UserMenu />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-240 px-6 pb-16 text-[15px]">
        {children}
      </main>
    </>
  );
}
