import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import assert from 'node:assert/strict';
const root = 'dist/aimi/browser';
const files = readdirSync(root, { recursive: true });
assert(
  files.some((f) => f.endsWith('.woff2')),
  'Local font is missing.',
);
for (const file of files.filter((f) => /\.(?:html|js|css|svg)$/.test(f))) {
  const code = readFileSync(join(root, file), 'utf8');
  assert(
    !/E2E_PRIVATE_FIXTURE|LV-05|FLEET-NORTH|FLEET-SOUTH|demo-password/i.test(code),
    'Test records in ' + file,
  );
  if (!file.endsWith('.js'))
    assert(
      !/(?:url\(\s*['"]?|(?:src|href)=['"])(?:https?:|\/\/)/i.test(code),
      'External resource in ' + file,
    );
  if (file.endsWith('.html'))
    assert(!/<style\b|<script(?![^>]*\bsrc=)/i.test(code), 'Unexpected inline style or script in ' + file);
}
console.log('Local fonts, offline assets and test fixture exclusion verified.');
