import { renderMermaidSVG } from "beautiful-mermaid";

// Draws the docs' ```mermaid blocks, which GitHub also draws. The docs pages are
// static, so this runs at build time and the browser only gets the SVG.
export function Mermaid({ chart }: { chart: string }) {
  const svg = renderMermaidSVG(chart, {
    bg: "var(--color-canvas)",
    fg: "var(--color-fg)",
    line: "var(--color-muted)",
    accent: "var(--color-accent)",
    muted: "var(--color-muted)",
    surface: "var(--color-panel)",
    border: "var(--color-line)",
    font: "system-ui",
    transparent: true,
    padding: 8,
  })
    // The renderer always loads its font from Google. Ours is a system font.
    .replace(/@import url\([^)]*\);/, "");

  return (
    <div
      className="my-6 overflow-x-auto [&>svg]:mx-auto [&>svg]:h-auto [&>svg]:max-w-full"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
