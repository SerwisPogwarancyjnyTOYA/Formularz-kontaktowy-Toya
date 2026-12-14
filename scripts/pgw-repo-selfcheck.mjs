import fs from 'node:fs';
import path from 'node:path';
const root = process.cwd();
const mustExist = ['index.html','app.css','config.js','app.js','healthcheck.html','admin.html','smoke-test.html','data/devices.json','data/drawings.json','data/parts.json','data/drive-drawings-map.full.json','assets/logos/yato-wordmark-clean.png'];
const errors = [];
for (const rel of mustExist) { if (!fs.existsSync(path.join(root, rel))) errors.push(`missing: ${rel}`); }
for (const rel of fs.readdirSync(path.join(root, 'data')).filter(x => x.endsWith('.json')).map(x => 'data/' + x)) { try { JSON.parse(fs.readFileSync(path.join(root, rel), 'utf8')); } catch (e) { errors.push(`bad json: ${rel} ${e.message}`); } }
const config = fs.readFileSync(path.join(root, 'config.js'), 'utf8');
const version = (config.match(/version:\s*'([^']+)'/) || [])[1];
if (!version) errors.push('config.js: brak wersji');
const app = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
if (!app.includes('buildSmokeTest')) errors.push('app.js smoke test helpers missing');
// Kod dopisany po zamknięciu modułu (})();) nie widzi `state` i psuje wybór urządzenia.
if (app.trimEnd().lastIndexOf('})();') !== app.trimEnd().length - 5) errors.push('app.js: kod po zamknięciu modułu })();');
if (errors.length) { console.error(errors.join('\n')); process.exit(1); }
console.log(`PGW selfcheck OK — ${version}`);
