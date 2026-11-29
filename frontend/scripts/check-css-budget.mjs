import { readdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = fileURLToPath(new URL('../dist/', import.meta.url));
const files = await readdir(dist, { recursive: true, withFileTypes: true });
const stylesheets = files.filter(file => file.isFile() && file.name.endsWith('.css'));
if (!stylesheets.length) throw new Error('The production build contains no stylesheets.');

const sizes = await Promise.all(stylesheets.map(file => stat(path.join(file.parentPath, file.name))));
const bytes = sizes.reduce((total, file) => total + file.size, 0);
const budget = 250 * 1024;
console.log(`Production CSS: ${(bytes / 1024).toFixed(2)} KiB across ${sizes.length} files (${bytes} bytes; limit <${budget}).`);
if (bytes >= budget) process.exitCode = 1;
