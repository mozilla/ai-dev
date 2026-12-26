import { remarkMdxMermaid } from "fumadocs-core/mdx-plugins";
import { loader, update } from "fumadocs-core/source";
import { pageSchema } from "fumadocs-core/source/schema";
import { applyMdxPreset } from "fumadocs-mdx/config";
import { defineDocs } from "fumadocs-mdx/macro";

import { remarkRepoDocs, toSitePath } from "@/lib/docs-markdown";

const docs = defineDocs({
  dir: "../../docs/hackbot",
  docs: {
    // Titles come from the compiled content, so it is needed up front.
    async: false,
    // Unused, and it makes the compiled docs import fumadocs-core, which can't be
    // resolved from there: no node_modules above it.
    postprocess: { includeProcessedMarkdown: false },
    schema: pageSchema.partial({ title: true }),
    mdxOptions: applyMdxPreset({
      remarkPlugins: (plugins) => [
        remarkRepoDocs,
        remarkMdxMermaid,
        ...plugins,
      ],
      valueToExport: ["title"],
    }),
  },
});

export const source = loader(
  update(docs.toFumadocsSource())
    .page((page) => ({
      ...page,
      path: toSitePath(page.path),
      data: { ...page.data, title: page.data._exports.title as string },
    }))
    .build(),
  { baseUrl: "/docs" }
);
