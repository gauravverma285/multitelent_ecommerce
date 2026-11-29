import { defineConfig } from "orval";

/**
 * Generates typed TanStack Query hooks + Zod schemas from the backend OpenAPI
 * documents (exported by `manage.py spectacular`, see scripts/export-openapi.sh).
 * Generated files are committed; CI regenerates them and fails on drift.
 */
const namespaces = ["platform", "admin", "store"] as const;

export default defineConfig(
  Object.fromEntries(
    namespaces.flatMap((ns) => [
      [
        ns,
        {
          input: { target: `./openapi/${ns}.yaml` },
          output: {
            mode: "single",
            target: `./src/generated/${ns}/index.ts`,
            client: "react-query",
            httpClient: "fetch",
            clean: false,
            prettier: false,
            override: {
              mutator: { path: "./src/http.ts", name: "apiFetch" },
              query: { signal: true },
            },
          },
        },
      ],
      [
        `${ns}-zod`,
        {
          input: { target: `./openapi/${ns}.yaml` },
          output: {
            mode: "single",
            target: `./src/generated/${ns}/zod.ts`,
            client: "zod",
            prettier: false,
          },
        },
      ],
    ]),
  ),
);
