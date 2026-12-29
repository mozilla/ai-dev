import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    projects: [
      // Logic and server code.
      {
        extends: true,
        test: {
          name: "node",
          environment: "node",
          include: ["**/*.test.ts"],
        },
      },
      // Component tests that need a DOM.
      {
        extends: true,
        test: {
          name: "jsdom",
          environment: "jsdom",
          include: ["**/*.test.tsx"],
          setupFiles: ["./vitest.setup.ts"],
        },
      },
    ],
  },
  resolve: {
    tsconfigPaths: true,
    alias: {
      // Next.js handles "server-only" itself. Outside Next.js, importing the
      // package throws, so tests get an empty module instead.
      "server-only": `${import.meta.dirname}/__mocks__/empty.ts`,
    },
  },
});
