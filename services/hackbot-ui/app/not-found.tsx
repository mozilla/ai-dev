import Link from "next/link";

import { linkClass } from "@/components/ui";

export default function NotFound() {
  return (
    <main className="mx-auto my-16 px-6 text-center text-[15px]">
      <h1 className="mb-2 text-lg font-semibold">Page not found</h1>
      <Link href="/" className={linkClass}>
        Go to Hackbot Launchpad
      </Link>
    </main>
  );
}
