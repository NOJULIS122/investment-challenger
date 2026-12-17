import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {financials, scenario} from './analysis.js';
import {comparisons} from './orbis.js';
import {readWorkbook} from './workbook.js';

for (const name of ['a','b']) {
  test(`case ${name}: reconcile financing and compare cases over five years`, async () => {
    const workbook = await readWorkbook(await readFile(new URL(`../examples/fictional-case-${name}.xlsx`,import.meta.url)));
    const assumptions = {growth:2,margin:10,years:3,multiple:6,equity:15000,debt:0,cash:0,distributions:0,
      entryDebt:1171,transactionCosts:100,target:10};
    const result = financials(workbook,assumptions);
    const {seller,downside} = result.returnComparison;
    assert.equal(downside.entryBridge.impliedPurchaseEquity,16071);
    assert.equal(downside.entryBridge.funding,16171);
    assert.equal(downside.entryReconciliation,0);
    assert.equal(seller.values.years,5);
    assert.equal(downside.values.years,5);
    assert.ok(Math.abs(seller.exitEbitda-workbook.plan.at(-1).ebitda) < 1e-8);
    assert.equal(downside.moic,downside.exitEquity / assumptions.equity);
    assert.ok(Math.abs(downside.irr-100*(downside.moic**.2-1)) < 1e-8);
    assert.match(scenario(workbook,{...assumptions,entryPurchaseEquity:16000}).gap,/differs from asking EV/);
    assert.equal(scenario(workbook,{...assumptions,years:null}).values.years,5);
    const peers = comparisons(workbook,result.values);
    assert.equal(peers.target.period,'2021–2025');
    assert.ok(peers.rows.length > 0);
    assert.ok(peers.rows.every(row=>!row.primaryThresholdEligible && row.limitations.some(note=>note.includes('target period'))));
  });
}
