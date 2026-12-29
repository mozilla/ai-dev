import { DocsLayout } from "fumadocs-ui/layouts/docs";
import { RootProvider } from "fumadocs-ui/provider/next";
import type { Metadata } from "next";

import { source } from "@/lib/source";

export const metadata: Metadata = {
  title: { default: "Hackbot Docs", template: "%s | Hackbot Docs" },
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    // Dark only, like the rest of the app.
    <RootProvider
      theme={{ enabled: false }}
      search={{ options: { api: "/docs/search" } }}
    >
      <DocsLayout
        tree={source.getPageTree()}
        nav={{ title: "🚀 Hackbot Docs", url: "/docs" }}
        links={[{ text: "← Hackbot", url: "/" }]}
        githubUrl="https://github.com/mozilla/ai-dev"
        themeSwitch={{ enabled: false }}
      >
        {children}
      </DocsLayout>
    </RootProvider>
  );
}
