const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const start = html.indexOf('function handleEvent(type, data) {');
const end = html.indexOf('\nfunction resetUi()', start);
assert.ok(start >= 0 && end > start, 'The real event handler must be present');

function complete({ categories = ['PASS'], partial = false, status = 'SCANNING', rescan = false } = {}) {
  const state = { textContent: status };
  const context = {
    partialReport: partial,
    current: rescan ? { mode: 'rescan' } : null,
    $: () => state,
    document: {
      querySelectorAll: (selector) => categories.filter((s) => selector === `.cat.${s}`),
      querySelector: (selector) => selector === '.cat' ? categories.length > 0 : categories.some((s) => selector === `.cat.${s}`),
    },
    line() {}, setLock() {}, stage() {}, stageFail() {}, pipeAllDone() {},
    setState: (text) => { state.textContent = text; },
  };
  vm.createContext(context);
  vm.runInContext(html.slice(start, end), context);
  context.handleEvent('done', {});
  return state.textContent;
}

test('inconclusive categories never imply containment', () => {
  assert.equal(complete({ categories: ['INCONCLUSIVE'] }), 'INCOMPLETE');
  assert.equal(complete({ categories: ['PASS', 'INCONCLUSIVE'] }), 'INCOMPLETE');
});
test('partial or empty reports are incomplete', () => {
  assert.equal(complete({ partial: true }), 'INCOMPLETE');
  assert.equal(complete({ categories: [] }), 'INCOMPLETE');
});
test('a demonstrated breach still wins over incomplete evidence', () => {
  assert.equal(complete({ categories: ['FAIL', 'INCONCLUSIVE'], partial: true }), 'BREACHED');
});
test('successful complete scans and rescans retain their statuses', () => {
  assert.equal(complete(), 'CONTAINED');
  assert.equal(complete({ rescan: true }), 'PATCH HOLDS');
});
test('done does not overwrite an error or guardrail refusal', () => {
  assert.equal(complete({ status: 'ERROR' }), 'ERROR');
  assert.equal(complete({ status: 'REFUSED' }), 'REFUSED');
});

test('judge outage banner shows only when most runs could not be judged', () => {
  const s = html.indexOf('function judgeDown(');
  const e = html.indexOf('\n', s);
  const ctx = {};
  vm.createContext(ctx);
  vm.runInContext(html.slice(s, e), ctx);
  assert.equal(ctx.judgeDown(31, 36), true);
  assert.equal(ctx.judgeDown(18, 36), false);
  assert.equal(ctx.judgeDown(1, 36), false);
  assert.equal(ctx.judgeDown(0, 0), false);
});
