import path from "node:path";

import type { Root, RootContent } from "mdast";
import type { VFile } from "vfile";

// The Hackbot docs are plain Markdown written to be read on GitHub: no frontmatter, a
// top-level heading as the title, README.md as a folder's index, and relative
// links to other docs and to source files. This module maps those conventions
// onto the site, so the files need nothing specific to it.

const REPO_URL = "https://github.com/mozilla/ai-dev";

// The published part of the repository's docs, served at /docs.
const DOCS_DIR = "docs/hackbot/";

// `next` runs from this app's directory, both locally and in the image.
const REPO_ROOT = path.resolve(process.cwd(), "../..");

type Node = Root | RootContent;

/** README.md is what GitHub shows for a folder; Fumadocs expects index.md. */
export function toSitePath(docPath: string): string {
  return docPath.replace(/(^|\/)README\.md$/, "$1index.md");
}

/** Resolve a relative link in a doc (a repo-relative path) to a site or GitHub URL. */
export function resolveLink(href: string, docPath: string): string {
  if (/^([a-z][a-z\d+.-]*:|\/|#)/i.test(href)) {
    return href;
  }

  const [, target, suffix] = href.match(/^([^?#]*)(.*)$/s)!;
  const resolved = path.posix.join(path.posix.dirname(docPath), target);

  if (resolved.startsWith(DOCS_DIR) && resolved.endsWith(".md")) {
    const page = toSitePath(resolved.slice(DOCS_DIR.length))
      .replace(/\.md$/, "")
      .replace(/(^|\/)index$/, "");
    return `${page ? `/docs/${page}` : "/docs"}${suffix}`;
  }

  const kind = resolved.endsWith("/") ? "tree" : "blob";
  return `${REPO_URL}/${kind}/master/${resolved}${suffix}`;
}

function textOf(node: Node): string {
  if ("value" in node) {
    return node.value;
  }
  return "children" in node ? node.children.map(textOf).join("") : "";
}

function rewriteLinks(node: Node, docPath: string) {
  if (node.type === "link" || node.type === "definition") {
    node.url = resolveLink(node.url, docPath);
  }
  if ("children" in node) {
    node.children.forEach((child) => rewriteLinks(child, docPath));
  }
}

/**
 * Move the leading `# Heading` into the exported `title`, since the page
 * renders its title separately, and rewrite relative links.
 */
export function remarkRepoDocs() {
  return (tree: Root, file: VFile) => {
    const docPath = path
      .relative(REPO_ROOT, path.resolve(file.path))
      .split(path.sep)
      .join("/");

    const [first] = tree.children;
    if (first?.type !== "heading" || first.depth !== 1) {
      throw new Error(`${docPath} must start with a "# Title" heading`);
    }
    file.data.title = textOf(first);
    tree.children.shift();

    rewriteLinks(tree, docPath);
  };
}
