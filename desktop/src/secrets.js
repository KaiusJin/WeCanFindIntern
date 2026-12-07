const fs = require("node:fs/promises");
const path = require("node:path");
const { safeStorage } = require("electron");

async function readSecrets(filePath) {
  try {
    return JSON.parse(await fs.readFile(filePath, "utf8"));
  } catch (error) {
    if (error.code === "ENOENT") return {};
    throw error;
  }
}

async function writeSecrets(filePath, payload) {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Operating-system secure storage is unavailable.");
  }
  await fs.mkdir(path.dirname(filePath), { recursive: true });
  const temporaryPath = `${filePath}.tmp`;
  await fs.writeFile(temporaryPath, JSON.stringify(payload, null, 2), { mode: 0o600 });
  await fs.rename(temporaryPath, filePath);
  await fs.chmod(filePath, 0o600);
}

// A key saved under another app name (or keychain) cannot be read; treat it as unset so it can be entered again.
function decrypt(value) {
  if (!value) return "";
  try {
    return safeStorage.decryptString(Buffer.from(value, "base64"));
  } catch {
    return "";
  }
}

async function getSecrets(userData, names) {
  const payload = await readSecrets(path.join(userData, "secrets.json"));
  return Object.fromEntries(names.map((name) => [name, decrypt(payload[name])]));
}

async function setSecrets(userData, values) {
  const filePath = path.join(userData, "secrets.json");
  const payload = await readSecrets(filePath);
  for (const [name, value] of Object.entries(values)) {
    if (value) payload[name] = safeStorage.encryptString(String(value)).toString("base64");
    else delete payload[name];
  }
  await writeSecrets(filePath, payload);
}

module.exports = { getSecrets, setSecrets };
