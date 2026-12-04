import fs from "node:fs";
import path from "node:path";
import { transformWithEsbuild, type Plugin } from "vite";

/** Serve complete browser distributions without rebuilding their dependency graphs. */
export function browserLibrariesSameOrigin(
  rootDir: string,
  base: string,
): Plugin {
  const libraries = [
    {
      id: "mermaid",
      entry: "mermaid.esm.min.mjs",
      chunks: "chunks/mermaid.esm.min",
    },
    {
      id: "@aiden0z/pptx-renderer",
      entry: "aiden0z-pptx-renderer.browser.es.js",
      chunks: null,
    },
  ].map((library) => {
    const source = path.resolve(rootDir, "node_modules", library.id);
    const { version } = JSON.parse(
      fs.readFileSync(path.join(source, "package.json"), "utf8"),
    ) as { version: string };
    const assetDir = `assets/${library.id.split("/").pop()}-${version}`;
    return { ...library, source, assetDir };
  });
  let buildTarget: string | string[] | false = false;
  return {
    name: "octop-browser-libraries-same-origin",
    apply: "build",
    config() {
      return {
        build: {
          rollupOptions: {
            external: libraries.map(({ id }) => id),
            output: {
              paths: Object.fromEntries(
                libraries.map(({ id, assetDir, entry }) => [
                  id,
                  `${base}${assetDir}/${entry}`,
                ]),
              ),
            },
          },
        },
      };
    },
    configResolved(config) {
      buildTarget = config.build.target;
    },
    async writeBundle(options) {
      if (!options.dir) return;
      for (const { source, assetDir, entry, chunks } of libraries) {
        const target = path.join(options.dir, assetDir);
        fs.mkdirSync(target, { recursive: true });
        fs.copyFileSync(
          path.join(source, "dist", entry),
          path.join(target, entry),
        );
        if (chunks) {
          fs.cpSync(
            path.join(source, "dist", chunks),
            path.join(target, chunks),
            {
              recursive: true,
              filter: (source) => !source.endsWith(".map"),
            },
          );
        }
        // Keep the app’s browser syntax target, processing one file at a time.
        if (buildTarget) {
          for (const name of fs.readdirSync(target, { recursive: true })) {
            if (typeof name !== "string" || !/\.m?js$/.test(name)) continue;
            const file = path.join(target, name);
            const result = await transformWithEsbuild(
              fs.readFileSync(file, "utf8"),
              file,
              {
                target: buildTarget,
                minify: true,
                legalComments: "inline",
              },
            );
            fs.writeFileSync(file, result.code);
          }
        }
        fs.copyFileSync(
          path.join(source, "LICENSE"),
          path.join(target, "LICENSE"),
        );
      }
    },
  };
}
