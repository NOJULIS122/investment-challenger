import {DatabaseSync} from 'node:sqlite';
import {readFileSync, statSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {finite} from './workbook.js';

const catalog = JSON.parse(gunzipSync(readFileSync(new URL('./config/orbis_benchmarks.json.gz', import.meta.url))));
const supplementary = JSON.parse(readFileSync(new URL('./config/orbis_peer_references.json', import.meta.url)));
const {index:cpi, base_year:baseYear} = JSON.parse(readFileSync(new URL('./config/cpi.json', import.meta.url)));

export function growthPriceContext(workbook, nominal) {
  const opening = workbook.actual[0].year, closing = workbook.actual.at(-1).year;
  const startIndex = cpi[opening], endIndex = cpi[closing];
  const real = finite(nominal) && startIndex > 0 && endIndex > 0
    ? 100 * ((1 + nominal / 100) * (startIndex / endIndex) ** (1 / (closing - opening)) - 1) : null;
  const assumption = workbook.profile['Forecast inflation (%)'];
  return {opening,closing,nominal,real,startIndex,endIndex,baseYear,forecastInflation:finite(assumption) ? assumption : null};
}
const bands = [[2000, 10000, '2–10m'], [10000, 50000, '10–50m'], [50000, 200000, '50–200m']];
const bandOf = value => bands.find(([low, high]) => value >= low && (high === 200000 ? value <= high : value < high))?.[2];
const fields = {growth: 'five_year_revenue_multiple', real_growth: 'five_year_revenue_multiple',
  margin: 'ebitda_margin', margin_change: 'margin_change_pp', staff: 'staff_ratio', materials: 'materials_ratio'};
const references = {
  productivity: {field: 'productivity_candidate', label: 'Revenue per employee (€k)',
    note: 'Orbis employee counts may use a different reporting date or averaging convention.'},
  productivity_change: {field: 'productivity_change_candidate', label: 'Five-year change in revenue per employee (%)',
    note: 'Orbis headcount conventions are unverified. Change is measured over five years.'},
  fixed_assets: {label: 'Tangible fixed assets / revenue (%)',
    note: 'Compares balance-sheet asset intensity. CAPEX and asset additions measure investment flows.'},
  nwc: {field: 'trade_nwc_candidate', label: 'Inventory + total debtors − total creditors / revenue (%)',
    note: 'Orbis debtors and creditors may include non-trade balances. The case uses trade balances.'},
  operating_cash_margin: {label: 'Reported operating cash flow / revenue (%)',
    note: 'Compares reported operating cash flow. The case free cash flow may include investment cash flows.'}
};
const cuts = [10, 25, 50, 75, 90];
const adjacent = {'2–10m': ['2–50m', ['2–10m','10–50m']],
  '10–50m': ['2–200m', ['2–10m','10–50m','50–200m']],
  '50–200m': ['10–200m', ['10–50m','50–200m']]};
let database;
let years = new Map();

export function databaseStatus() {
  const path = process.env.IC_ORBIS_RESEARCH_DB;
  if (!path) return {mode: 'aggregates'};
  try {
    const stat = statSync(path);
    if (!database || database.path !== path || database.modified !== stat.mtimeMs) {
      const connection = new DatabaseSync(path, {readOnly: true});
      try { connection.prepare('SELECT 1 FROM research_metrics LIMIT 1').get(); }
      catch (error) { connection.close(); throw error; }
      database?.connection.close();
      database = {path, modified: stat.mtimeMs, connection};
      years = new Map();
    }
    return {mode: 'full', bytes: stat.size};
  } catch {
    return {mode: 'unavailable'};
  }
}

function accounts(end, basis) {
  const key = `${end}:${basis}`;
  if (!years.has(key)) {
    const codes = basis === 'Consolidated' ? ['C1', 'C2'] : ['U1', 'U2'];
    const rows = database.connection.prepare(`
      WITH year AS (SELECT *, COUNT(*) OVER (PARTITION BY bvd_id) AS alternatives
        FROM research_metrics WHERE country='DE' AND months=12 AND basis='Local GAAP'
        AND closing_date>=? AND closing_date<? AND consolidation IN (?,?))
      SELECT bvd_id, closing_date, consolidation, nace, starting_revenue, revenue, ebitda, ebit,
             employee_costs, material_costs, employees, capex, ebitda_margin, margin_change_pp,
             staff_ratio, materials_ratio, five_year_revenue_multiple,
             productivity_candidate, productivity_change_candidate, trade_nwc_candidate, inventory, debtors, creditors, cfo,
             (SELECT value FROM reconciled_values v
              WHERE v.bvd_id=year.bvd_id AND v.closing_date=year.closing_date
                AND v.consolidation=year.consolidation AND v.months=year.months
                AND v.basis=year.basis AND v.field='tangible_fixed_assets'
                AND v.currency='EUR' AND v.unit='thousand' AND v.conflict=0) AS tangible_assets
      FROM year WHERE alternatives=1 AND starting_revenue BETWEEN 2000 AND 200000
    `).all(`${end}-01-01`, `${end + 1}-01-01`, ...codes);
    if (years.size >= 6) years.delete(years.keys().next().value);
    years.set(key, rows);
  }
  return years.get(key);
}

function percentile(sorted, cut) {
  const index = (sorted.length - 1) * cut / 100;
  const start = Math.floor(index);
  return sorted[start] + (index - start) * (sorted[Math.ceil(index)] - sorted[start]);
}

function liveGroup(metric, industry, band, end, basis) {
  const prefixes = catalog.related_members[industry] ?? [industry];
  const allowed = Object.values(adjacent).find(([name]) => name === band)?.[1] ?? [band];
  const rows = accounts(end, basis).flatMap(row => {
    if (!allowed.includes(bandOf(row.starting_revenue)) || !prefixes.some(prefix => String(row.nace).replace('.', '').startsWith(prefix))) return [];
    let value = row[fields[metric] ?? references[metric]?.field];
    if (metric === 'fixed_assets' && finite(row.tangible_assets) && row.tangible_assets >= 0 && row.revenue > 0)
      value = 100 * row.tangible_assets / row.revenue;
    if (metric === 'operating_cash_margin' && finite(row.cfo) && row.revenue > 0)
      value = 100 * row.cfo / row.revenue;
    if (metric.endsWith('growth')) {
      const factor = metric === 'real_growth' ? cpi[end - 5] / cpi[end] : 1;
      value = finite(value) && value > 0 ? 100 * ((value * factor) ** .2 - 1) : null;
    }
    return finite(value) ? [{row, value}] : [];
  });
  if (rows.length < 30) return null;
  const values = rows.map(x => x.value).sort((a, b) => a - b);
  return {sample_size: rows.length, percentiles: Object.fromEntries(cuts.map(cut => [cut, percentile(values, cut)])), rows};
}

export function buildPeerReferences() {
  if (databaseStatus().mode !== 'full') throw new Error('Set IC_ORBIS_RESEARCH_DB to the full database.');
  const result = [];
  for (const year of [2024, 2025]) {
    const period = `${year - 5}–${year}`;
    for (const accounting_basis of ['Consolidated','Unconsolidated']) {
      const industries = new Set(accounts(year, accounting_basis).map(row => String(row.nace).slice(0, 2)));
      for (const industry of industries) {
        if (!/^\d{2}$/.test(industry)) continue;
        for (const [,,revenue_group] of bands) for (const metric of Object.keys(references)) {
          const value = liveGroup(metric, industry, revenue_group, year, accounting_basis);
          if (value) result.push({metric, industry, revenue_group, period, accounting_basis, price_basis:'Nominal',
            sample_size:value.sample_size, percentiles:value.percentiles});
        }
      }
    }
  }
  return result;
}

function names(rows) {
  const result = {};
  const conn = database.connection;
  const source = conn.prepare("SELECT id FROM sources WHERE path LIKE '%/Orbis_Investment_Challenger_Master_65096_LOCAL_ONLY.csv' LIMIT 1").get();
  if (!source) return result;
  for (let i = 0; i < rows.length; i += 250) {
    const ids = rows.slice(i, i + 250).map(({row}) => row.bvd_id);
    const matches = conn.prepare(`
      SELECT p.bvd_id, MIN(json_extract(r.data,'$.company')) AS company
      FROM periods p JOIN source_rows r USING(source_id,source_row)
      WHERE p.source_id=? AND p.bvd_id IN (${ids.map(() => '?').join(',')})
      GROUP BY p.bvd_id`).all(source.id, ...ids);
    for (const match of matches) result[match.bvd_id] = match.company;
  }
  return result;
}

export function comparisons(workbook, plan, withPeers = false) {
  const {profile, actual} = workbook;
  const raw = String(profile.NACE ?? profile['NACE industry'] ?? '').trim();
  const division = raw.match(/^[A-Z]?\s*(\d{2})(?:\.?\d{2})?(?:\s*[-–—:]\s+.+)?$/i)?.[1]
    ?? (!raw && /manufactur\w*\s+(?:of\s+)?conveyor/i.test(profile.Business ?? '') ? '28' : null);
  const germany = /^(germany|de|deutschland)$/i.test(String(profile.Country ?? '').trim()) ||
    (!profile.Country && /\bGermany\b/i.test(profile.Location ?? ''));
  const stated = String(profile['Accounting basis'] ?? '').toLowerCase();
  const basis = ['consolidated','unconsolidated'].includes(stated) ? stated[0].toUpperCase() + stated.slice(1) : null;
  const last = actual.at(-1);
  const first = actual[0];
  const band = bandOf(first.revenue);
  const mode = databaseStatus().mode;
  const target = {division, band:band ?? null, period:`${first.year}–${last.year}`, basis};
  if (!division || !germany || !band) return {mode, target, rows: [],
    limitation:'A German target with an identified NACE division and an eligible opening revenue band is required.'};
  const rows = [];
  const metrics = [...Object.keys(fields), ...Object.keys(references)];
  for (const metric of metrics) {
    const reference = references[metric];
    const price = metric === 'real_growth' ? 'Real' : 'Nominal';
    for (const candidateBasis of basis === 'Unconsolidated' ? [basis] : basis ? [basis, 'Unconsolidated'] : ['Unconsolidated','Consolidated']) {
      const periods = [last.year, last.year - 1];
      let matched;
      for (const [end, wider] of [...periods.map(end => [end, false]), ...periods.map(end => [end, true])]) {
        const selectedBand = wider ? adjacent[band][0] : band;
        const window = `${end - 5}–${end}`;
        for (const group of wider ? [division] : [division, ...(catalog.fallbacks[division] ?? [])]) {
          const value = mode === 'full' ? liveGroup(metric, group, selectedBand, end, candidateBasis) :
            (reference ? supplementary : catalog.aggregates).find(r => r.metric === (metric === 'real_growth' ? 'growth' : metric) &&
              r.price_basis === price && r.industry === group && r.revenue_group === selectedBand && r.period === window &&
              r.accounting_basis === candidateBasis && r.sample_size >= 30);
          if (!value) continue;
          const limitations = [
            reference && reference.note,
            wider && 'Opening revenue band was broadened.',
            window !== target.period && `Peer period ${window} differs from target period ${target.period}.`,
            !basis ? 'Target accounting basis is unconfirmed.' : basis !== candidateBasis && 'Accounting bases differ.'
          ].filter(Boolean);
          const formal = limitations.length === 0;
          const {percentiles, sample_size: count} = value;
          const seller = plan[metric];
          const low = ['staff','materials'].includes(metric);
          const warning = reference ? null : !finite(seller) ? 'Cannot check' :
            (low ? seller < percentiles[10] : seller > percentiles[90]) ? 'Red' :
            (low ? seller < percentiles[25] : seller > percentiles[75]) ? 'Amber' : 'No percentile warning';
          matched = {metric, reference, price, group, description: catalog.industry_labels[group], band: selectedBand,
            period: window, basis: candidateBasis, count, percentiles, formal, warning, limitations,
            primaryThresholdEligible:formal && finite(seller),
            primaryWarning:formal ? warning : 'Cannot check',
            fallback: wider ? 'Adjacent revenue bands' : end !== last.year ? 'Prior five-year window' : group !== division ? 'Related industry' : 'NACE division'};
          if (withPeers === metric && value.rows) {
            const companyNames = names(value.rows);
            matched.peers = value.rows.map(({row, value: observation}) => ({
              company: companyNames[row.bvd_id] ?? null, nace: row.nace,
              closingYear: Number(row.closing_date.slice(0,4)), startingRevenue: row.starting_revenue,
              closingRevenue: row.revenue, ebitda: row.ebitda, ebit: row.ebit, staffCosts: row.employee_costs,
              materialsCosts: row.material_costs, employees: row.employees, capex: row.capex,
              ...(metric === 'nwc' ? {inventory:row.inventory, debtors:row.debtors, creditors:row.creditors} : {}),
              ...(metric === 'fixed_assets' ? {tangibleAssets: row.tangible_assets} : {}),
              ...(metric === 'operating_cash_margin' ? {operatingCashFlow: row.cfo} : {}),
              observation
            }));
          }
          break;
        }
        if (matched) break;
      }
      if (matched) rows.push(matched);
      if (matched && basis === candidateBasis) break;
    }
  }
  return {mode, target, rows,
    limitation:'Formal thresholds require the same opening revenue band, historical window and confirmed accounting basis, in the same NACE division or a defined related-industry group, with at least 30 usable peers for the metric.'};
}
