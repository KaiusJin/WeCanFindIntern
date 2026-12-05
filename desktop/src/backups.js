const fs = require("node:fs");
const fsp = require("node:fs/promises");
const path = require("node:path");

const DAY_MS = 24 * 60 * 60 * 1000;
const MAX_AUTOMATIC_BACKUPS = 14;
const SQLITE_HEADER = Buffer.from("SQLite format 3\0", "ascii");

function timestamp() {
  return new Date().toISOString().replace(/[:.]/g, "-");
}

async function verifySqliteFile(filePath) {
  const handle = await fsp.open(filePath, "r");
  try {
    const header = Buffer.alloc(16);
    const { bytesRead } = await handle.read(header, 0, 16, 0);
    if (bytesRead < 16 || !header.equals(SQLITE_HEADER)) {
      throw new Error("Selected file is not a valid SQLite database backup.");
    }
  } finally {
    await handle.close();
  }
}

class DatabaseBackups {
  constructor(paths) {
    this.paths = paths;
    this.origin = null;
    this.token = null;
    this.timer = null;
    this.running = null;
    this.stopped = true;
  }

  bindBackend(origin, token) {
    this.origin = origin;
    this.token = token;
  }

  async create(label = "manual") {
    if (this.running) return this.running;
    this.running = this.createUnsafe(label).finally(() => { this.running = null; });
    return this.running;
  }

  async createUnsafe(label) {
    await fsp.mkdir(this.paths.backups, { recursive: true, mode: 0o700 });
    if (process.platform !== "win32") await fsp.chmod(this.paths.backups, 0o700);
    const safeLabel = label.replace(/[^a-z0-9_-]/gi, "-").toLowerCase();
    const finalPath = path.join(this.paths.backups, `${timestamp()}-${safeLabel}.sqlite3`);
    const temporaryPath = `${finalPath}.tmp`;
    try {
      if (this.origin && this.token) {
        const response = await fetch(`${this.origin}/desktop/backup`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-WeCanFindIntern-Token": this.token,
          },
          body: JSON.stringify({ destination: temporaryPath }),
        });
        if (!response.ok) {
          const detail = await response.text();
          throw new Error(`Online SQLite backup failed (${response.status}): ${detail}`);
        }
      } else if (fs.existsSync(this.paths.userDatabase)) {
        await fsp.copyFile(this.paths.userDatabase, temporaryPath);
      } else {
        throw new Error("User database does not exist yet.");
      }
      await verifySqliteFile(temporaryPath);
      await fsp.rename(temporaryPath, finalPath);
      if (process.platform !== "win32") await fsp.chmod(finalPath, 0o600);
      await this.pruneAutomaticBackups();
      return finalPath;
    } catch (error) {
      await fsp.rm(temporaryPath, { force: true });
      throw error;
    }
  }

  async list() {
    await fsp.mkdir(this.paths.backups, { recursive: true, mode: 0o700 });
    if (process.platform !== "win32") await fsp.chmod(this.paths.backups, 0o700);
    const names = (await fsp.readdir(this.paths.backups))
      .filter((name) => name.endsWith(".sqlite3"))
      .sort()
      .reverse();
    if (process.platform !== "win32") {
      await Promise.all(names.map((name) =>
        fsp.chmod(path.join(this.paths.backups, name), 0o600)));
    }
    return Promise.all(names.map(async (name) => {
      const filePath = path.join(this.paths.backups, name);
      const stats = await fsp.stat(filePath);
      return { name, path: filePath, size: stats.size, modifiedAt: stats.mtime.toISOString() };
    }));
  }

  async pruneAutomaticBackups() {
    const automatic = (await this.list())
      .filter((entry) => entry.name.endsWith("-automatic.sqlite3"));
    await Promise.all(automatic.slice(MAX_AUTOMATIC_BACKUPS)
      .map((entry) => fsp.rm(entry.path, { force: true })));
  }

  async scheduleRestore(sourcePath) {
    await verifySqliteFile(sourcePath);
    const pendingPath = path.join(this.paths.runtime, "pending-restore.sqlite3");
    await fsp.mkdir(this.paths.runtime, { recursive: true, mode: 0o700 });
    await fsp.copyFile(sourcePath, `${pendingPath}.tmp`);
    await fsp.rename(`${pendingPath}.tmp`, pendingPath);
  }

  async applyPendingRestore() {
    const pendingPath = path.join(this.paths.runtime, "pending-restore.sqlite3");
    if (!fs.existsSync(pendingPath)) return false;
    let safetyBackup = null;
    if (fs.existsSync(this.paths.userDatabase)) {
      safetyBackup = await this.create("pre-restore");
    }
    try {
      await this.restoreUnsafe(pendingPath);
      await fsp.rm(pendingPath, { force: true });
      return true;
    } catch (restoreError) {
      if (safetyBackup) {
        try {
          await this.restoreUnsafe(safetyBackup);
        } catch (rollbackError) {
          throw new AggregateError(
            [restoreError, rollbackError],
            "Database restore failed and the automatic rollback also failed.",
          );
        }
      }
      await fsp.rename(
        pendingPath,
        path.join(this.paths.backups, `${timestamp()}-failed-restore.sqlite3`),
      );
      throw restoreError;
    }
  }

  async restoreUnsafe(backupPath) {
    await verifySqliteFile(backupPath);
    await fsp.mkdir(this.paths.data, { recursive: true, mode: 0o700 });
    const target = this.paths.userDatabase;
    const staged = `${target}.restoring`;
    await fsp.copyFile(backupPath, staged);
    await fsp.rm(`${target}-wal`, { force: true });
    await fsp.rm(`${target}-shm`, { force: true });
    await fsp.rename(staged, target);
    if (process.platform !== "win32") await fsp.chmod(target, 0o600);
  }

  async start() {
    this.stopped = false;
    const backups = await this.list();
    const latestAutomatic = backups.find((entry) => entry.name.endsWith("-automatic.sqlite3"));
    const age = latestAutomatic
      ? Math.max(0, Date.now() - Date.parse(latestAutomatic.modifiedAt))
      : DAY_MS;
    this.scheduleAutomatic(Math.max(0, DAY_MS - age));
  }

  scheduleAutomatic(delay) {
    this.timer = setTimeout(async () => {
      try {
        await this.create("automatic");
      } catch (error) {
        console.error("Automatic database backup failed", error);
      } finally {
        if (!this.stopped) this.scheduleAutomatic(DAY_MS);
      }
    }, delay);
    this.timer.unref();
  }

  async stop() {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    await this.running;
  }
}

module.exports = { DatabaseBackups };
