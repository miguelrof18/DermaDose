const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../../dermadose/app/web/resultados.js'), 'utf8');
function context(request = () => { throw new Error('Unexpected request'); }) {
  const ctx = vm.createContext({URLSearchParams, request});
  vm.runInContext(source.slice(0, source.indexOf('byId("results-filters").addEventListener')), ctx);
  return ctx;
}

test('legacy summary loads every filtered page, starting from the displayed page', async () => {
  const cases = [
    {procedimiento: 'ICP', psd_gy: 0, ka_r_gy: .65},
    {procedimiento: 'Intervención coronaria percutánea (ICP)', psd_gy: null, ka_r_gy: 1.95},
    {procedimiento: 'TAVI', psd_gy: 2, ka_r_gy: 3},
  ];
  const calls = [];
  const ctx = context(async url => {
    const query = new URL(url, 'http://localhost').searchParams;
    assert.equal(query.get('sala'), 'A');
    const page = Number(query.get('pagina'));
    calls.push(page);
    return {filas: [cases[page - 1]]};
  });
  vm.runInContext('requestVersion = 4', ctx);
  const rows = await ctx.loadProcedureSummary({filas: [cases[1]], total: 3, por_pagina: 1, pagina: 2},
    new URLSearchParams({sala: 'A'}), 4);
  assert.deepEqual(calls, [1, 3]);
  const icp = rows.find(row => row.procedimiento === 'Intervención coronaria percutánea');
  assert.equal(icp.n, 2);
  assert.equal(icp.n_psd, 1);
  assert.equal(icp.psd_media_gy, 0);
  assert.equal(icp.n_ka_r, 2);
  assert.equal(icp.ka_r_media_gy, 1.3);
  assert.equal(icp.ka_r_mediana_gy, 1.3);
  assert.equal(icp.media_sobre_nrd_pct, 100);
  assert.equal(rows.find(row => row.procedimiento === 'TAVI').nrd_ka_r_gy, null);
});

test('native summary does not fetch again; obsolete requests stop', async () => {
  const ctx = context();
  const summary = [];
  assert.equal(await ctx.loadProcedureSummary({procedimientos: summary}, new URLSearchParams(), 0), summary);
  assert.equal(await ctx.loadProcedureSummary({filas: [], total: 2, por_pagina: 1, pagina: 1},
    new URLSearchParams(), 99), null);
});
