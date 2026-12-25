import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, mkdtempSync, writeFileSync, mkdirSync, copyFileSync, rmSync } from 'node:fs';
import { resolve } from 'node:path';
import { execFileSync } from 'node:child_process';
import { lintSource } from './lint.mjs';
test('template safety and labels fail closed', () => {
  for (const input of [
    '<p>{{order.forecast}}</p>',
    '<p [innerHTML]="test"></p>',
    '<span>{{ cost | money:currency }}</span>',
    '@if(visible){<p>{{ downtime }}</p>}',
  ]) {
    assert(lintSource(input, 'bad.html').length > 0);
  }
  assert(lintSource('x.bypassSecurityTrustHtml(s)', 'bad.ts').length > 0);
  assert(lintSource('sessionStorage.setItem(x,y)', 'bad.ts').length > 0);
  assert.deepEqual(
    lintSource(
      '<app-basis-label [basis]="row.basis">{{row.cost | money:currency}}</app-basis-label>',
      'good.html',
    ),
    [],
  );
});
test('a changed OpenAPI breaks the contract gate without altering the workspace', () => {
  mkdirSync('.angular', { recursive: true });
  const tmp = mkdtempSync(resolve('scripts', 'contract-'));
  try {
    mkdirSync(resolve(tmp, 'scripts'), { recursive: true });
    mkdirSync(resolve(tmp, 'src/app/core'), { recursive: true });
    const source = readFileSync('scripts/contract.mjs', 'utf8').replace(
      '../../backend/openapi.json',
      '../openapi.json',
    );
    writeFileSync(resolve(tmp, 'scripts/contract.mjs'), source);
    copyFileSync('src/app/core/contract.generated.ts', resolve(tmp, 'src/app/core/contract.generated.ts'));
    const api = JSON.parse(readFileSync('../backend/openapi.json', 'utf8'));
    delete api.paths['/api/v1/auth/me'];
    writeFileSync(resolve(tmp, 'openapi.json'), JSON.stringify(api));
    assert.throws(
      () =>
        execFileSync(process.execPath, [resolve(tmp, 'scripts/contract.mjs'), '--check'], { stdio: 'pipe' }),
      /API drift/,
    );
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});
