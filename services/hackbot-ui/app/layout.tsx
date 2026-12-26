import type { Metadata } from "next";

import "./globals.css";
import { SentryUser } from "@/components/SentryUser";

export const metadata: Metadata = {
  title: "Hackbot Launchpad",
  description: "Launch and observe hackbot agents",
};

// What the console, the docs and the login page share. Each adds its own frame.
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark scheme-dark">
      <body className="flex min-h-screen flex-col">
        <SentryUser />
        {children}
      </body>
    </html>
  );
}
