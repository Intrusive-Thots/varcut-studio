#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const isWin = process.platform === "win32";
const [action, ...rest] = process.argv.slice(2);

function run(cmd, args, hint) {
  const res = spawnSync(cmd, args, { cwd: root, stdio: "inherit", shell: false });
  if (res.error) {
    console.error(`[ERROR] Failed to launch '${cmd}': ${res.error.message}`);
    if (hint) console.error(hint);
    process.exit(1);
  }
  process.exit(res.status ?? 1);
}

function venvBin(name) {
  return isWin
    ? path.join(root, "services", "worker", ".venv", "Scripts", `${name}.exe`)
    : path.join(root, "services", "worker", ".venv", "bin", name);
}

function systemPython() {
  if (!isWin) return "python3";
  const venvPy = venvBin("python");
  if (existsSync(venvPy)) return venvPy;
  const pyCheck = spawnSync("py", ["-3.12", "-c", "import sys; print(sys.executable)"], { encoding: "utf8" });
  if (pyCheck.status === 0 && pyCheck.stdout.trim()) return pyCheck.stdout.trim();
  return "python";
}

switch (action) {
  case "dev":
    if (isWin) run("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(root, "scripts", "start.ps1"), ...rest]);
    else run("bash", [path.join(root, "scripts", "start.sh"), ...rest]);
    break;
  case "setup":
    if (isWin) run("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(root, "scripts", "setup.ps1"), ...rest]);
    else run("bash", [path.join(root, "scripts", "setup.sh"), ...rest]);
    break;
  case "setup:local":
    if (isWin) run("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(root, "scripts", "setup.ps1"), "-LocalML", "-InstallComfyUI", "-DownloadModels", ...rest]);
    else run("bash", [path.join(root, "scripts", "setup.sh"), "--local-ml", "--comfyui", "--download-models", ...rest]);
    break;
  case "setup:keys":
    run(systemPython(), [path.join(root, "scripts", "configure_keys.py"), ...rest]);
    break;
  case "setup:models":
    run(venvBin("python"), [path.join(root, "scripts", "download_models.py"), ...rest], "Run `npm run setup` first to create the worker venv.");
    break;
  case "test":
    run(venvBin("pytest"), [path.join(root, "services", "worker", "tests"), "-q", ...rest], "Run `npm run setup` first to create the worker venv.");
    break;
  default:
    console.error(`Unknown task: ${action}`);
    process.exit(2);
}
