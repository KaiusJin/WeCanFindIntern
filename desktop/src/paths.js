const path = require("node:path");

function desktopPaths(app) {
  const projectRoot = path.resolve(__dirname, "../..");
  const userData = app.getPath("userData");
  const target = `${process.platform}-${process.arch}`;
  const resources = app.isPackaged ? process.resourcesPath : projectRoot;
  const nativeRoot = app.isPackaged ? process.resourcesPath : path.join(projectRoot, "desktop", "resources");
  const data = path.join(userData, "data");
  return {
    projectRoot,
    userData,
    resources,
    data,
    userDatabase: path.join(data, "user.sqlite3"),
    catalogDatabase: path.join(data, "catalog.sqlite3"),
    runtime: path.join(userData, "runtime"),
    logs: path.join(userData, "logs"),
    backups: path.join(userData, "backups"),
    backendBundle: path.join(nativeRoot, "backend", target),
  };
}

module.exports = { desktopPaths };
