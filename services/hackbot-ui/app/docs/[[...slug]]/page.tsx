import {
  DocsBody,
  DocsDescription,
  DocsPage,
  DocsTitle,
} from "fumadocs-ui/layouts/docs/page";
import defaultMdxComponents from "fumadocs-ui/mdx";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Mermaid } from "@/components/Mermaid";
import { source } from "@/lib/source";

type PageProps = { params: Promise<{ slug?: string[] }> };

// Every page is known at build time.
export const dynamicParams = false;

export function generateStaticParams() {
  return source.generateParams();
}

export async function generateMetadata({
  params,
}: PageProps): Promise<Metadata> {
  const page = source.getPage((await params).slug);
  if (!page) {
    notFound();
  }
  return { title: page.data.title, description: page.data.description };
}

export default async function Page({ params }: PageProps) {
  const page = source.getPage((await params).slug);
  if (!page) {
    notFound();
  }

  const { body: Content, toc, title, description } = page.data;
  return (
    <DocsPage toc={toc}>
      <DocsTitle>{title}</DocsTitle>
      <DocsDescription>{description}</DocsDescription>
      <DocsBody>
        <Content components={{ ...defaultMdxComponents, Mermaid }} />
      </DocsBody>
    </DocsPage>
  );
}
