import {XMLParser} from 'fast-xml-parser';
import {posix} from 'node:path';
import yauzl from 'yauzl';

const expected = ['Read me', 'Company profile', 'P&L', 'Fixed assets', 'Balance sheet',
  'Cash flow', 'EBITDA adjustments', 'Net debt & NWC', 'Business plan', 'KPIs', 'Data room index'];

const history = {
  'P&L': {revenue: 'Revenue (Umsatzerlöse)', ebitda: 'EBITDA (reported)', ebit: 'EBIT',
    da: '-Depreciation and amortisation', materials: '-Cost of materials', staff: '-Personnel expenses',
    other: '-Other operating expenses', employees: 'Employees (year-end headcount)'},
  'Fixed assets': {capex: 'Additions (capex)', depreciation: '-Depreciation'},
  'Balance sheet': {inventory: 'Inventories', receivables: 'Trade receivables', payables: 'Trade payables'}
};
const forecast = {revenue: 'Revenue', ebitda: 'EBITDA', ebit: 'EBIT', materials: '-Cost of materials',
  staff: '-Personnel expenses', other: '-Other operating expenses', depreciation: '-Depreciation',
  capex: '-Capex', nwcChange: '-Change in trade NWC', taxes: '-Taxes',
  simpleFcf: 'Simple free cash flow (EBITDA - capex - change in NWC - taxes)',
  employees: 'Employees', da: 'D&A', operatingNwcChange: 'Change in operating NWC', fcff: 'Seller FCFF'};
export const finite = value => typeof value === 'number' && Number.isFinite(value);
export const ratio = (a, b, scale = 1) => finite(a) && finite(b) && b > 0 ? scale * a / b : null;
export const cagr = (a, b, years) => finite(a) && finite(b) && a > 0 && b > 0 && years > 0
  ? 100 * ((b / a) ** (1 / years) - 1) : null;
export const sum = values => values.every(finite) ? values.reduce((a, b) => a + b, 0) : null;

const parser = new XMLParser({ignoreAttributes:false, removeNSPrefix:true, parseTagValue:false,
  trimValues:false, isArray: (name, path) => new Set(['Relationship','workbook.sheets.sheet',
    'worksheet.sheetData.row','worksheet.sheetData.row.c','sst.si','sst.si.r']).has(path)});

function xmlFiles(buffer) {
  return new Promise((resolve, reject) => {
    yauzl.fromBuffer(buffer, {lazyEntries:true}, (error, zip) => {
      if (error) return reject(new Error('Please select a valid .xlsx workbook.'));
      let size = 0;
      const files = new Map();
      zip.on('error', reject);
      zip.on('end', () => resolve(files));
      zip.on('entry', entry => {
        size += entry.uncompressedSize;
        if (size > 32_000_000) {
          zip.close();
          reject(new Error('Workbook exceeds the supported template size.'));
          return;
        }
        if (!entry.fileName.startsWith('xl/') || !/\.(?:xml|rels)$/.test(entry.fileName)) return zip.readEntry();
        zip.openReadStream(entry, (failure, stream) => {
          if (failure) return reject(failure);
          const parts = [];
          stream.on('data', chunk => parts.push(chunk));
          stream.on('error', reject);
          stream.on('end', () => {
            const xml = Buffer.concat(parts).toString('utf8');
            if (/<!DOCTYPE|<!ENTITY/i.test(xml)) { zip.close(); reject(new Error('Invalid worksheet XML.')); return; }
            files.set(entry.fileName, xml);
            zip.readEntry();
          });
        });
      });
      zip.readEntry();
    });
  });
}

function content(value) {
  const text = value && typeof value === 'object' ? value['#text'] ?? '' : value ?? '';
  return String(text).replace(/&#(x[0-9a-f]{1,6}|[0-9]{1,7});/gi, (original, entity) => {
    const point = entity[0].toLowerCase() === 'x' ? parseInt(entity.slice(1),16) : Number(entity);
    return point <= 0x10ffff ? String.fromCodePoint(point) : original;
  });
}
const items = value => Array.isArray(value) ? value : value == null ? [] : [value];
const stringValue = value => content(value?.t) || items(value?.r).map(part => content(part.t)).join('');
function cellValue(cell, strings) {
  const value = content(cell.v);
  switch (cell['@_t']) {
    case 'inlineStr': return stringValue(cell.is);
    case 's': return strings[Number(value)] ?? null;
    case 'b': return value === '1';
    case 'str': case 'd': case 'e': return value || null;
    default: return value !== '' && Number.isFinite(Number(value)) ? Number(value) : null;
  }
}

function section(rows, label, sheet) {
  const indexes = rows.flatMap((row, i) => row[0] === label ? [i] : []);
  if (indexes.length !== 1) throw new Error(`Expected one "${label}" heading in ${sheet}.`);
  const index = indexes[0];
  return {axis: rows[index].slice(1), rows: rows.slice(index + 1)};
}

function number(rows, label, col) {
  const found = rows.filter(row => row[0] === label);
  return found.length === 1 && finite(found[0][col]) ? found[0][col] : null;
}

function fields(rows, mapping, col) {
  return Object.fromEntries(Object.entries(mapping).map(([field, label]) => {
    const negative = label.startsWith('-');
    const value = number(rows, negative ? label.slice(1) : label, col);
    return [field, value === null ? null : value * (negative ? -1 : 1)];
  }));
}

function adjustments(rows, label, total, year, opening) {
  const part = section(rows, label, 'EBITDA adjustments');
  const index = part.axis.findIndex(value => Number(value) === year) + 1;
  const items = [];
  let reported = null;
  let declared = null;
  if (index) for (const row of part.rows) {
    const name = row[0];
    const value = finite(row[index]) ? row[index] : null;
    if (name === total) { declared = value; break; }
    if (/^[AB]\. /.test(name ?? '')) break;
    if (/^Reported EBITDA$|^EBITDA \(reported\)$/i.test(name ?? '')) reported = value;
    else if (name) {
      const explanationColumn = part.axis.indexOf('Explanation');
      items.push({name, value, explanation: explanationColumn < 0 ? '' : row[explanationColumn + 1] ?? '',
        repeated: part.axis.some((heading, i) => i + 1 !== index && /^\d{4}$/.test(String(heading))
          && finite(row[i + 1]) && row[i + 1] !== 0)});
    }
  }
  const rebuilt = sum([reported, ...items.map(item => item.value)]);
  return {reported, declared, items, value: rebuilt !== null && finite(opening) &&
    finite(declared) && Math.abs(reported - opening) < .001 && Math.abs(rebuilt - declared) < .001 ? rebuilt : null};
}

export async function readWorkbook(buffer) {
  const files = await xmlFiles(buffer);
  const parse = path => files.has(path) ? parser.parse(files.get(path)) : {};
  const index = parse('xl/workbook.xml').workbook?.sheets?.sheet ?? [];
  const relationships = items(parse('xl/_rels/workbook.xml.rels').Relationships?.Relationship);
  const strings = items(parse('xl/sharedStrings.xml').sst?.si).map(stringValue);
  const sheets = {};
  const formulas = [];
  const findings = [];
  for (const name of [...expected, ...['Valuation references'].filter(name => index.some(sheet => sheet['@_name'] === name))]) {
    const sheet = index.find(item => item['@_name'] === name);
    const target = relationships.find(rel => rel['@_Id'] === sheet?.['@_id'])?.['@_Target'];
    if (!target) throw new Error(`Required worksheet missing: ${name}.`);
    const path = target.startsWith('/') ? target.slice(1) : posix.normalize(posix.join('xl', target));
    const cells = new Map();
    const rows = [];
    for (const row of items(parse(path).worksheet?.sheetData?.row)) {
      const values = [];
      for (const cell of items(row.c)) {
        const address = cell['@_r'];
        const letters = address?.match(/^[A-Z]+/)?.[0];
        if (!letters) continue;
        const col = [...letters].reduce((n, letter) => 26 * n + letter.charCodeAt(0) - 64, 0) - 1;
        const value = cellValue(cell, strings);
        cells.set(address, value);
        if (cell.f !== undefined) {
          const expression = content(cell.f);
          formulas.push({sheet:name, cell:address, expression, result:value});
          if (value === null || expression.includes('#REF!')) findings.push(`${name}!${address}: check saved formula.`);
        }
        if (value !== null) values[col] = value;
      }
      if (values.length) rows.push(Array.from(values, value => value ?? null));
    }
    sheets[name] = rows;
    if ([...Object.keys(history), 'Business plan', 'EBITDA adjustments', 'Cash flow', 'Net debt & NWC'].includes(name)
        && !/^eur thousand\b/i.test(String(cells.get('A3') ?? '').trim())) throw new Error(`Expected EUR thousand units on ${name}.`);
  }
  const years = section(sheets['P&L'], 'Financial year', 'P&L').axis.map(Number);
  if (years.length < 2 || years.length > 6 || !years.every((year, i) => Number.isInteger(year) && year === years[0] + i))
    throw new Error('Expected two to six consecutive historical years.');
  const actual = years.map(year => ({year}));
  for (const [sheet, mapping] of Object.entries(history)) {
    const part = section(sheets[sheet], sheet === 'Balance sheet' ? '31 December' : 'Financial year', sheet);
    if (String(part.axis.map(Number)) !== String(years)) throw new Error(`Historical years differ on ${sheet}.`);
    actual.forEach((row, i) => Object.assign(row, fields(part.rows, mapping, i + 1)));
  }
  const last = actual.at(-1);
  const planYears = Array.from({length: 5}, (_, i) => last.year + i + 1);
  const planSheet = sheets['Business plan'];
  const projection = section(planSheet, 'Projection', 'Business plan');
  const assumptions = section(planSheet, 'Assumptions', 'Business plan');
  const axis = [`${last.year}A`, ...planYears.map(year => `${year}P`)];
  if ([projection, assumptions].some(part => String(part.axis) !== String(axis)))
    throw new Error('Expected the latest actual and five consecutive forecast years.');
  const plan = planYears.map((year, i) => ({year, ...fields(projection.rows, forecast, i + 2),
    taxRate: number(assumptions.rows, 'Tax rate', i + 2)}));
  const profile = Object.fromEntries(sheets['Company profile'].filter(row => row[0] && row[1] != null));
  for (const [i, row] of actual.entries()) {
    const assets = number(sheets['Balance sheet'], 'Total assets', i + 1);
    const funding = number(sheets['Balance sheet'], 'Total equity and liabilities', i + 1);
    if (finite(assets) && finite(funding) && Math.abs(assets - funding) > .001) findings.push(`${row.year}: balance sheet does not balance.`);
  }
  for (const key of ['revenue', 'ebitda', 'ebit']) {
    const value = number(projection.rows, forecast[key], 1);
    if (!finite(value) || !finite(last[key]) || Math.abs(value - last[key]) > .001)
      findings.push(`Forecast opening ${key.toUpperCase()} does not reconcile with the latest historical year.`);
  }
  const adj = sheets['EBITDA adjustments'];
  return {sheets, formulas, findings, profile, actual, plan,
    seller: adjustments(adj, 'A. As presented by the seller (information memorandum)', 'Management-adjusted EBITDA', last.year, last.ebitda),
    buyer: adjustments(adj, "B. Normalised view of a buyer's financial due diligence (illustrative)", 'Normalised EBITDA', last.year, last.ebitda)};
}
