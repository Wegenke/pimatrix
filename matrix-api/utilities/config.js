/**
 * Load the project's config.json (or config.example.json until install.sh creates it).
 * Shared settings for the API; the Python side reads the same file via matrix_core.py.
 */
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const PROJECT_ROOT = path.resolve(__dirname, '..', '..');

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

export function loadConfig() {
  const main = path.join(PROJECT_ROOT, 'config.json');
  const example = path.join(PROJECT_ROOT, 'config.example.json');
  const file = fs.existsSync(main) ? main : example;
  try {
    const cfg = readJson(file);
    console.log(`Loaded settings from ${path.basename(file)}`);
    return cfg;
  } catch (err) {
    console.error(`Could not read ${file}: ${err.message}`);
    process.exit(1);
  }
}

/** Resolve a config path: absolute stays as-is, relative is under the project folder. */
export function resolvePath(p) {
  return path.isAbsolute(p) ? p : path.join(PROJECT_ROOT, p);
}
