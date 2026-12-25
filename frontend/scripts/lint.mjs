import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseTemplate } from '@angular/compiler';
import ts from 'typescript';

const sensitive = /\b\w*(?:forecast|downtime|cost)\w*\b/i;
export function lintTemplate(html, name = 'template') {
  const errors = [];
  const parsed = parseTemplate(html, name, { preserveWhitespaces: true });
  for (const e of parsed.errors ?? []) errors.push(String(e));
  const visit = (node, labelled = false) => {
    const tagged = labelled || node.name === 'app-basis-label';
    const expressions = [node.value?.source, ...(node.inputs ?? []).map((i) => i.value?.source)];
    if (!tagged && expressions.some((e) => e && sensitive.test(e))) {
      errors.push(
        name +
          ':' +
          (node.sourceSpan.start.line + 1) +
          ' Forecast, cost or downtime requires app-basis-label.',
      );
    }
    for (const key of ['children', 'branches', 'cases'])
      for (const child of node[key] ?? []) visit(child, tagged);
    if (node.empty) visit(node.empty, tagged);
  };
  for (const root of parsed.nodes) visit(root);
  return errors;
}
export function lintSource(source, name) {
  const errors = [];
  if (/innerHTML|bypassSecurityTrust\w*|\b(?:localStorage|sessionStorage|indexedDB)\b/.test(source))
    errors.push(name + ' Unsafe browser API.');
  if (name.endsWith('.html')) return errors.concat(lintTemplate(source, name));
  const file = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true);
  function visit(node) {
    if (ts.isPropertyAssignment(node) && node.name.getText(file) === 'template') {
      if (ts.isStringLiteralLike(node.initializer)) errors.push(...lintTemplate(node.initializer.text, name));
      else errors.push(name + ' Component templates must be static.');
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
  return errors;
}
if (pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const errors = [];
  for (const file of readdirSync('src', { recursive: true })) {
    if (!/\.(ts|html)$/.test(file) || /(?:spec|generated)\.ts$/.test(file)) continue;
    errors.push(...lintSource(readFileSync(join('src', file), 'utf8'), file));
  }
  if (errors.length) throw Error(errors.join('\n'));
}
