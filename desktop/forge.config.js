const fs = require("node:fs");
const path = require("node:path");

const projectRoot = path.resolve(__dirname, "..");
const rendererWeb = path.join(projectRoot, "frontend", "dist");
const nativeTarget = `${process.platform}-${process.arch}`;
const macInstallGuide = path.join(__dirname, "assets", "INSTALL-macOS.txt");
const extraResource = [
  rendererWeb,
  path.join(projectRoot, "database"),
  path.join(__dirname, "resources", "public-job-manifest.txt"),
  path.join(__dirname, "resources", "backend"),
  path.join(__dirname, "resources", "postgres"),
]
  .filter((source) => fs.existsSync(source));

module.exports = {
  packagerConfig: {
    asar: true,
    executableName: "WeCanFindIntern",
    appBundleId: "com.wecanfindintern.desktop",
    icon: path.join(__dirname, "assets", process.platform === "darwin" ? "icon.icns" : "icon.ico"),
    extraResource,
    ignore: [/^\/(build|assets|resources|out)(?:\/|$)/],
    // Seal the complete bundle even when no Apple Developer ID is available.
    // Gatekeeper will still require the user to approve the app manually, but
    // strict code-signature verification can distinguish it from a damaged app.
    osxSign: {
      identity: "-",
      identityValidation: false,
      continueOnError: false,
      preAutoEntitlements: false,
      preEmbedProvisioningProfile: false,
      strictVerify: true,
      optionsForFile: () => ({ hardenedRuntime: false, timestamp: "none" }),
    },
  },
  makers: [
    { name: "@electron-forge/maker-zip", platforms: ["darwin"] },
    {
      name: "@electron-forge/maker-dmg",
      config: {
        format: "ULFO",
        contents: (options) => [
          { x: 160, y: 280, type: "file", path: options.appPath },
          { x: 498, y: 280, type: "link", path: "/Applications" },
          {
            x: 329,
            y: 400,
            type: "file",
            path: macInstallGuide,
            name: "First Launch Guide.txt",
          },
        ],
        additionalDMGOptions: { filesystem: "APFS" },
      },
    },
    {
      name: "@electron-forge/maker-squirrel",
      config: {
        name: "WeCanFindIntern",
        setupExe: "WeCanFindInternSetup.exe",
        setupIcon: path.join(__dirname, "assets", "icon.ico"),
      },
    },
  ],
  hooks: {
    prePackage: async () => {
      const executableSuffix = process.platform === "win32" ? ".exe" : "";
      const required = [
        path.join(rendererWeb, "index.html"),
        path.join(rendererWeb, "icons.svg"),
        path.join(rendererWeb, "mark.svg"),
        path.join(rendererWeb, "appearance.js"),
        path.join(rendererWeb, "licenses.txt"),
        path.join(rendererWeb, "geo", "us-states-10m.json"),
        path.join(rendererWeb, "geo", "canada-provinces.geojson"),
        path.join(projectRoot, "database", "schema.sql"),
        path.join(__dirname, "resources", "public-job-manifest.txt"),
        path.join(
          __dirname,
          "resources", "backend", nativeTarget, "wecanfindintern-backend",
          `wecanfindintern-backend${executableSuffix}`,
        ),
        path.join(__dirname, "resources", "postgres", nativeTarget, "bin", `postgres${executableSuffix}`),
        path.join(__dirname, "resources", "postgres", nativeTarget, "bin", `pg_restore${executableSuffix}`),
      ];
      // Bundles use content hashes; validate exactly what the generated document loads.
      const entry = path.join(rendererWeb, "index.html");
      if (fs.existsSync(entry)) {
        const references = [...fs.readFileSync(entry, "utf8").matchAll(/(?:src|href)="(\/assets\/[^"?#]+)"/g)].map((match) => match[1]);
        if (!references.some((file) => file.endsWith(".js")) || !references.some((file) => file.endsWith(".css"))) {
          throw new Error("Frontend bundles are missing; run npm --prefix frontend run build.");
        }
        required.push(...references.map((file) => path.join(rendererWeb, file.slice(1))));
      }
      const missing = required.filter((candidate) => !fs.existsSync(candidate));
      if (missing.length) {
        throw new Error(`Desktop native resources are incomplete:\n${missing.join("\n")}`);
      }
    },
  },
};
