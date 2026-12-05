import { readFile, readdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { transform } from "esbuild";

const root = fileURLToPath(new URL("../src/", import.meta.url));
async function files(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  return (await Promise.all(entries.map((entry) => entry.isDirectory() ? files(path.join(directory, entry.name)) : path.join(directory, entry.name)))).flat();
}

export function importProblem(file, target) {
  const source = file.split("/");
  const destination = target.split("/");
  if (target.startsWith("../")) return "source cannot import outside src";
  if (source[0] === "shared" && destination[0] !== "shared") return "shared cannot depend on app or features";
  if (source[0] === "features" && destination[0] === "app") return "features cannot depend on app";
  if (destination[0] === "features" && (source[0] !== "features" || source[1] !== destination[1])) {
    if (file === "app/styles.ts" && target.endsWith(".css")) return null;
    if (destination.length !== 2 && !(destination.length === 3 && /^index(?:\.ts)?$/.test(destination[2]))) return "use the feature's public index.ts";
  }
  return null;
}

export async function checkBoundaries() {
  const errors = [];
  const sources = (await files(root)).filter((file) => /\.tsx?$/.test(file) && !file.endsWith(".d.ts") && !file.endsWith(".test.ts"));
  for (const absolute of sources) {
    const file = path.relative(root, absolute).split(path.sep).join("/");
    const source = await readFile(absolute, "utf8");
    // Includes type-only imports: these obey the same boundaries as runtime imports.
    const imports = [...source.matchAll(/(?:\b(?:import|export)\s+(?:type\s+)?(?:[\s\S]*?\s+from\s*)?|\bimport\s*\()\s*["']([^"']+)["']/g)];
    for (const match of imports) {
      const specifier = match[1];
      if (!specifier.startsWith(".")) continue;
      const target = path.posix.normalize(path.posix.join(path.posix.dirname(file), specifier));
      const problem = importProblem(file, target);
      if (problem) errors.push(`${file}: ${specifier}: ${problem}`);
      if (/shared\/lib\/http(?:\.ts)?$/.test(target) && !/(?:^|\/)(?:api|resumeApi)\.ts$/.test(file)) {
        const clause = match[0];
        if (/\b(getJson|sendJson|send|request)\b/.test(clause) || /import\s*\*/.test(clause)) errors.push(`${file}: HTTP requests belong in a feature api.ts`);
      }
    }
    const { code } = await transform(source, { loader: file.endsWith(".tsx") ? "tsx" : "ts", minifySyntax: false });
    if (file !== "shared/lib/http.ts" && /\bfetch\s*\(/.test(code)) errors.push(`${file}: fetch is only allowed in shared/lib/http.ts`);
    if (/\b(?:XMLHttpRequest|EventSource)\b/.test(code)) errors.push(`${file}: use the shared HTTP transport`);
    if (file.startsWith("features/") && !/(?:^|\/)(?:api|resumeApi)\.ts$/.test(file) && /["'`]\/api\//.test(code)) errors.push(`${file}: API routes belong in api.ts`);
  }
  if (errors.length) throw new Error(errors.join("\n"));
  console.log(`OK: ${sources.length} frontend modules respect app → features → shared and the HTTP boundary`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await checkBoundaries();
