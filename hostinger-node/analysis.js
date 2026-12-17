import {finite, ratio, sum, cagr} from './workbook.js';

export const labels = [
  ['growth', 'Revenue growth', '%'], ['margin', 'EBITDA margin', '%'],
  ['staff', 'Operating costs', '%'], ['productivity', 'Staff productivity', '€k / employee'],
  ['capex', 'Investment', '%'], ['nwc', 'Trade working capital', '%'],
  ['cash_flow', 'Cash flow', '€k'], ['adjusted_ebitda', 'Adjusted EBITDA', '€k'],
  ['asking_price', 'Asking price', '€k'], ['downside', 'Downside case', '×']
];
export const assessmentMetrics = {
  growth:'Five-year nominal revenue CAGR', margin:'Year 5 EBITDA margin', staff:'Year 5 combined operating costs / revenue',
  productivity:'Year 5 revenue / employee', capex:'Year 5 CAPEX / revenue', nwc:'Year 5 trade NWC / revenue',
  cash_flow:'Year 5 seller cash flow, on the workbook basis', adjusted_ebitda:'Adjusted EBITDA',
  asking_price:'Enterprise value', downside:'Downside MOIC'
};
export const scenarioFields = {
  growth: 'Downside revenue growth (%)', margin: 'Downside EBITDA margin (%)',
  years: 'Holding period (years)', multiple: 'Exit multiple', equity: 'Invested equity (EUR thousand)',
  debt: 'Exit debt (EUR thousand)', cash: 'Exit cash (EUR thousand)',
  distributions: 'Annual interim distributions (EUR thousand)', target: 'Required return (%)',
  entryPurchaseEquity: 'Entry equity purchase price after net debt (EUR thousand)',
  entryDebt: 'Entry acquisition financing debt (EUR thousand)',
  transactionCosts: 'Transaction costs (EUR thousand)' 
};
export const feedbackLabels = ['The tool helped me identify additional risks.', 'The tool helped me evaluate assumptions.',
  'The tool helped me prioritise concerns.', 'The tool would be useful in my work.'];

export function scenario(workbook, overrides = {}) {
  const values = Object.fromEntries(Object.entries(scenarioFields).map(([key, field]) =>
    [key, finite(overrides[key]) ? overrides[key] : finite(workbook.profile[field]) ? workbook.profile[field] : key === 'years' ? 5 : null]));
  const {growth, margin, years, multiple, equity, debt, cash, distributions, target, entryPurchaseEquity, entryDebt, transactionCosts} = values;
  const missing = Object.keys(values).filter(key => !['target','entryPurchaseEquity','entryDebt','transactionCosts'].includes(key) && values[key] === null);
  const targetNote = target === null ? ' Enter a required return to assess whether the scenario meets your target.' : '';
  const entryEv = workbook.profile['Asking price, EV (EUR thousand)'];
  const targetNetDebt = workbook.sheets['Net debt & NWC']?.find(row=>row[0]==='Net debt incl. debt-like items')?.[workbook.actual.length];
  const impliedPurchaseEquity = finite(entryEv) && finite(targetNetDebt) ? entryEv - targetNetDebt : null;
  const purchasePrice = entryPurchaseEquity ?? impliedPurchaseEquity;
  const funding = sum([equity,entryDebt]);
  const uses = sum([purchasePrice,transactionCosts]);
  const entryReconciliation = funding !== null && uses !== null ? funding - uses : null;
  const priceDifference = finite(entryPurchaseEquity) && impliedPurchaseEquity !== null ? entryPurchaseEquity-impliedPurchaseEquity : null;
  const entryBridge = {entryEv,targetNetDebt,impliedPurchaseEquity,purchasePrice,equity,entryDebt,transactionCosts,funding,uses,priceDifference,entryReconciliation};
  if (missing.length) return {values, entryBridge, missing, gap: 'Missing calculation inputs: ' + missing.map(key => scenarioFields[key]).join(', ') + '.' + targetNote};
  if (Math.abs(priceDifference ?? 0) > .01 || Math.abs(entryReconciliation ?? 0) > .01)
    return {values, entryBridge, entryReconciliation, gap: Math.abs(priceDifference ?? 0) > .01
      ? 'Entered equity purchase price differs from asking EV less target net debt.'
      : 'Acquisition funding differs from the equity purchase price plus transaction costs.'};
  const base = workbook.actual.at(-1).revenue;
  if (!(base > 0 && growth > -100 && margin >= 0 && Number.isInteger(years) && years >= 1 && years <= 30 &&
        multiple > 0 && equity > 0 && debt >= 0 && cash >= 0 && distributions >= 0 &&
        (entryPurchaseEquity === null || entryPurchaseEquity >= 0) && (entryDebt === null || entryDebt >= 0) && (transactionCosts === null || transactionCosts >= 0) && (target === null || target > -100)))
    return {values, entryBridge, gap: 'Review the holding period and scenario values. Equity and exit multiple must be positive.'};
  const year5Revenue = base * (1 + growth / 100) ** 5;
  const year5Ebitda = year5Revenue * margin / 100;
  const exitRevenue = base * (1 + growth / 100) ** years;
  const exitEbitda = exitRevenue * margin / 100;
  const exitEv = exitEbitda * multiple;
  const exitEquity = Math.max(0, exitEv - debt + cash);
  const proceeds = exitEquity + years * distributions;
  if (![year5Revenue, year5Ebitda, exitEv, proceeds].every(finite)) return {values, gap: 'Scenario amounts exceed the numerical range.'};
  const cashFlows = [-equity, ...Array(years).fill(distributions)];
  cashFlows[years] += exitEquity;
  let irr = null;
  if (proceeds > 0) {
    let lo = 0;
    let hi = 2;
    const npv = factor => cashFlows.reduce((total, flow, i) => total + flow / factor ** i, 0);
    while (npv(hi) > 0) hi *= 2;
    for (let i = 0; i < 120; i++) {
      const mid = (lo + hi) / 2;
      if (npv(mid) > 0) lo = mid;
      else hi = mid;
    }
    irr = 100 * ((lo + hi) / 2 - 1);
  }
  const notices = [];
  if (proceeds > equity * 100 || irr !== null && irr > 100) notices.push('The result exceeds the absolute review guide of 100× MOIC or 100% annual IRR. Review entry equity, exit EBITDA, the exit multiple, debt and cash. This guide identifies extreme values, not an investment limit.');
  if (target !== null && target < 0) notices.push('The entered required annual return is negative. Confirm the target.');
  return {values, entryBridge, entryReconciliation, year5Revenue, year5Ebitda, exitRevenue, exitEbitda, exitEv, exitEquity, proceeds, cashFlows, notices, moic: proceeds / equity, irr,
    targetGap: finite(irr) && finite(target) ? irr - target : null};
}

export function financials(workbook, overrides) {
  const {actual, plan, profile, seller, buyer} = workbook;
  const savedDa = workbook.sheets['Business plan'].find(row => row[0] === 'D&A');
  const end = {...plan.at(-1), da:plan.at(-1).da ?? savedDa?.[plan.length + 1] ?? null};
  const first = actual[0], base = actual.at(-1);
  const openingNwc = sum([base.inventory, base.receivables, finite(base.payables) ? -base.payables : null]);
  const nwc = plan.map((row, i) => ({year: row.year, change: row.nwcChange,
    balance: sum([openingNwc, ...plan.slice(0, i + 1).map(year => year.nwcChange)])}));
  const projected = scenario(workbook, overrides);
  const unreliable = ['revenue', 'ebitda', 'ebit'].filter(key => workbook.findings.some(
    issue => issue.startsWith(`Forecast opening ${key.toUpperCase()} `)));
  const inflation = profile['Forecast inflation (%)'];
  const growth = unreliable.includes('revenue') ? null : cagr(base.revenue, end.revenue, 5);
  const margin = unreliable.some(key => key === 'revenue' || key === 'ebitda') ? null : ratio(end.ebitda, end.revenue, 100);
  const returnComparison = finite(growth) && finite(margin) && margin >= 0 ? {
    seller:scenario(workbook,{...projected.values,years:5,growth,margin}),
    downside:scenario(workbook,{...projected.values,years:5})
  } : null;
  const asking = profile['Asking price, EV (EUR thousand)'];
  const historicalMargin = ratio(base.ebitda, base.revenue, 100);
  const simpleFcf = sum([end.ebitda, ...[end.capex, end.nwcChange, end.taxes].map(v => finite(v) ? -v : null)]);
  const values = {growth, margin, margin_change: sum([margin, finite(historicalMargin) ? -historicalMargin : null]),
    real_growth: finite(growth) && finite(inflation) && inflation > -100 ? 100 * ((1 + growth / 100) / (1 + inflation / 100) - 1) : null,
    operating_costs:ratio(sum([end.staff,end.materials,end.other]),end.revenue,100),
    staff: ratio(end.staff, end.revenue, 100), materials: ratio(end.materials, end.revenue, 100),
    other_costs: ratio(end.other, end.revenue, 100), productivity: ratio(end.revenue, end.employees),
    capex: ratio(end.capex, end.revenue, 100), nwc: ratio(nwc.at(-1).balance, end.revenue, 100),
    cash_flow: end.fcff ?? end.simpleFcf, adjusted_ebitda: seller.value,
    asking_price: finite(asking) && asking > 0 ? asking : null, downside: projected.moic ?? null};
  const questions = {
    growth: 'Which contracts and pricing assumptions support the forecast growth?',
    margin: 'What evidence supports the forecast profit margin?',
    staff: 'How do headcount, wages and input prices develop over the plan?',
    productivity: 'Can the seller provide year-end headcount and explain capacity?',
    capex: 'Which projects and maintenance expenditure support the forecast?',
    nwc: 'How do inventory, customer terms, supplier terms and financing change with growth?',
    cash_flow: 'How do CAPEX, taxes and working capital reconcile to seller cash flow?',
    adjusted_ebitda: 'Which adjustments have evidence that the costs will not recur?',
    asking_price: 'What comparable transactions support the valuation?',
    downside: 'How do the entry equity, exit multiple, debt and cash affect returns?'
  };
  const tangibleAssets = workbook.sheets['Balance sheet']
    .find(row => row[0] === 'Property, plant and equipment')?.[actual.length];
  const caseReferences = {
    productivity: ratio(base.revenue, base.employees),
    fixed_assets: ratio(tangibleAssets, base.revenue, 100),
    nwc: ratio(openingNwc, base.revenue, 100),
    reportedMargin: historicalMargin,
    adjustedMargin: ratio(seller.value, base.revenue, 100)
  };
  const growthPositive = finite(growth) && growth > 0;
  const historicalRatios = (field, scale = 100) => actual.map(row => ratio(row[field], row.revenue, scale));
  const productivityChange = cagr(caseReferences.productivity, values.productivity, 1);
  const historicalProductivity = actual.map(row => ratio(row.revenue, row.employees));
  const historicalNwc = actual.map(row => ratio(sum([row.inventory, row.receivables,
    finite(row.payables) ? -row.payables : null]), row.revenue, 100));
  const capexDepreciation = ratio(end.capex, end.depreciation);
  const flatNwc = growthPositive && nwc.every(row => row.change === 0);
  const valuation = {reported: ratio(asking, base.ebitda), seller: ratio(asking, seller.value),
    buyer: ratio(asking, buyer.value)};
  const supportedBuyerNames = new Set(buyer.items.filter(item=>item.value > 0 &&
    /schedule (?:shows|confirms)|documented.*(?:absorb|handover)/i.test(item.explanation ?? '') &&
    /absorb|without additional headcount/i.test(item.explanation ?? '')).map(item=>item.name));
  const adjustmentLines = [...seller.items,...buyer.items].filter(item => item.value > 0 && !supportedBuyerNames.has(item.name) &&
    (item.repeated || /salary|salaries|payroll|rent|owner.ceo/i.test(item.name) || !String(item.explanation).trim()));
  const internal = {
    margin: [historyComparison('EBITDA margin', historicalRatios('ebitda'), values.margin, '%',
      (_, high) => values.margin > high, 'Year 5 EBITDA margin exceeds the high in the company’s available history.')],
    staff: [['Staff cost ratio','staff','staff'], ['Material cost ratio','materials','materials'],
      ['Other operating expense ratio','other','other_costs']].map(([label,field,key]) =>
      historyComparison(label, historicalRatios(field), values[key], '%', low => values[key] < low,
        'The forecast cost share falls below the observed historical range. Ask what supports the saving.')),
    productivity: [historyComparison('Revenue per employee', historicalProductivity, values.productivity, '€k / employee',
      (_, high) => values.productivity > high, 'Forecast productivity exceeds the historical high.')],
    capex: [
      historyComparison('CAPEX / revenue', historicalRatios('capex'), values.capex, '%',
        low => growthPositive && values.capex < low, 'Revenue grows while CAPEX intensity falls below the historical range.'),
      historyComparison('CAPEX / depreciation', actual.map(row => ratio(row.capex, row.depreciation)), capexDepreciation, '×',
        low => growthPositive && capexDepreciation < low, 'Revenue grows while CAPEX relative to depreciation falls below the historical range.')
    ],
    nwc: [historyComparison('Trade NWC / revenue', historicalNwc, values.nwc, '%',
      low => growthPositive && values.nwc < low, 'The business grows while its trade working-capital share falls below the historical range.')],
    cash_flow: [cashComparison(end, simpleFcf, !unreliable.includes('ebit'))],
    adjusted_ebitda: [{label:'Adjustment evidence and reconciliation', status:!finite(seller.value) || !finite(buyer.value) ?
      'Cannot check' : adjustmentLines.length ? 'Review' : 'Within check',
      message:!finite(seller.value) || !finite(buyer.value) ? 'A complete, reconciled EBITDA bridge is required.' :
        adjustmentLines.length ? 'Recurring or undocumented add-backs need supporting evidence.' : 'The bridges reconcile. Confirm the basis of adjustments.',
      items:[...new Set(adjustmentLines.map(item => item.name))]}],
    asking_price: [valuationComparison(workbook, valuation.buyer)]
  };
  if (flatNwc) internal.nwc.unshift({label:'Incremental trade working capital',status:'Review',
    message:'The plan assumes zero additional trade working capital in every year despite revenue growth.'});
  const companyFinancials = [...actual, ...plan].map((row, i) => {
    const forecast = i >= actual.length;
    const source = (sheet, label) => workbook.sheets[sheet]?.find(item=>item[0]===label)?.[i+1] ?? null;
    return {year:row.year, period:forecast?'Forecast':'Actual', revenue:row.revenue, ebitda:row.ebitda,
      'EBITDA margin':ratio(row.ebitda,row.revenue,100), staff:ratio(row.staff,row.revenue,100),
      materials:ratio(row.materials,row.revenue,100), other:ratio(row.other,row.revenue,100), capex:row.capex,
      nwc:forecast ? nwc[i-actual.length].balance : sum([row.inventory,row.receivables,finite(row.payables)? -row.payables : null]),
      cashFlow:forecast ? row.simpleFcf : source('Cash flow','Free cash flow (CFO + CFI)'),
      cashOperating:forecast ? null : source('Cash flow','Cash flow from operating activities'),
      cashInvesting:forecast ? null : source('Cash flow','Cash flow from investing activities'),
      bankDebt:forecast ? null : source('Balance sheet','Liabilities to banks'),
      assets:forecast ? null : source('Balance sheet','Total assets'),
      cash:forecast ? null : source('Balance sheet','Cash and cash equivalents'),
      debt:forecast ? null : source('Net debt & NWC','Net debt incl. debt-like items')};
  });
  const costBridge = [['Staff','staff'],['Materials','materials'],['Other operating expenses','other']].map(([label,field]) => {
    const historicalShare = ratio(base[field],base.revenue);
    const baseline = finite(historicalShare) && finite(end.revenue) ? historicalShare * end.revenue : null;
    return {label,historicalShare:ratio(base[field],base.revenue,100),plannedShare:ratio(end[field],end.revenue,100),
      baseline,planned:end[field],impact:change(baseline,end[field])};
  });
  const capacityEvidence = workbook.sheets['Business plan'].map(row=>row[0]).find(line=>
    typeof line === 'string' && /^Seller.s comment:/i.test(line) && /capacity|shift|production/i.test(line)) ?? null;
  const operatingNwc = plan.map((row,index)=>({year:row.year,trade:row.nwcChange,operating:row.operatingNwcChange,
    unexplained:change(row.operatingNwcChange,row.nwcChange),
    cashImpact:finite(row.operatingNwcChange)? -row.operatingNwcChange:null}));
  const sellerEvidence = workbook.sheets['Business plan'].flat().filter(line=>
    typeof line === 'string' && /^Seller.s comment:/i.test(line) &&
    /capacity|shift|production|contracts?|procurement|suppliers?|inventory|payment/i.test(line));
  const connections = [];
  if (finite(growth) && growth > 0) connections.push('Revenue growth requires enough demand and delivery capacity. Check the timing and volume of signed customer contracts against the production plan.');
  if (finite(values.margin_change) && values.margin_change > 0) connections.push('The EBITDA margin expands. Check that staff, material and other cost savings can be achieved together and that higher output per employee is supported by staffing, shifts and available capacity.');
  if (finite(growth) && growth > 0) connections.push('Cross-check the CAPEX and maintenance plan against capacity needs. Check that inventory, customer collections and supplier terms support the working-capital cash requirements as sales grow.');
  const capacityFlags = [...internal.productivity, ...internal.capex, ...internal.nwc]
    .filter(item=>item.status === 'Review').map(item=>item.label);
  if (capacityFlags.length) connections.push(`The plan needs supporting evidence on ${capacityFlags.join(', ')}. Compare the seller’s explanation with the relevant operating schedules before drawing a conclusion.`);
  else if (connections.length) connections.push('The available history checks found no productivity, investment or working-capital exception. Verify the operating evidence before treating the plan as supported.');
  return {costSavings:sum(costBridge.map(row=>row.impact)),costBridge,capacityEvidence,operatingNwc,returnComparison,
    combinedInterpretation:{connections,sellerEvidence},
    entryEv:finite(profile['Asking price, EV (EUR thousand)']) ? profile['Asking price, EV (EUR thousand)'] : null, values: {...values, productivity_change:productivityChange}, companyFinancials, caseReferences,
    historicalGrowth: cagr(first.revenue, base.revenue, actual.length - 1), historicalMargin,
    nwc, simpleFcf, capexDepreciation, flatNwc, projected, questions, valuation, internal,
    adjustments: {seller, buyer}};
}

function change(current, previous) {
  return finite(current) && finite(previous) ? current - previous : null;
}

function historyComparison(label, values, planned, unit, trigger, message) {
  const valid = values.filter(finite);
  if (!finite(planned) || !valid.length) return {label, status:'Cannot check', message:'Requires the seller value and historical data on the same basis.'};
  const low = Math.min(...valid), high = Math.max(...valid);
  const review = trigger(low, high);
  return {label, status: review ? 'Review' : 'Within check', message: review ? message : 'Historical comparison',
    values: {planned, low, high, unit}};
}

function cashComparison(end, simpleFcf, reliable) {
  const afterTaxEbit = reliable && end.taxRate >= 0 && end.taxRate <= 1 && finite(end.taxRate) && finite(end.ebit)
    ? end.ebit * (1 - end.taxRate) : null;
  const subtract = value => finite(value) ? -value : null;
  const fcff = sum([afterTaxEbit, end.da, subtract(end.capex), subtract(end.operatingNwcChange)]);
  const isFcff = finite(end.fcff);
  const seller = isFcff ? end.fcff : end.simpleFcf;
  const rebuilt = isFcff ? fcff : simpleFcf;
  const delta = change(rebuilt, seller);
  const label = isFcff ? 'Seller FCFF reconciliation' : 'Seller simple cash flow reconciliation';
  const bridge = isFcff ? [
    ['Seller FCFF',seller], ['EBIT',end.ebit], ['Operating tax on EBIT',subtract(change(end.ebit,afterTaxEbit))],
    ['EBIT after operating taxes',afterTaxEbit], ['D&A',end.da], ['CAPEX',subtract(end.capex)],
    ['Change in operating NWC',subtract(end.operatingNwcChange)], ['Rebuilt FCFF',rebuilt], ['Difference',delta]
  ] : [
    ['Seller simple FCF',seller], ['EBITDA',end.ebitda], ['CAPEX',subtract(end.capex)],
    ['Change in trade NWC',subtract(end.nwcChange)], ['Cash taxes',subtract(end.taxes)], ['Rebuilt simple FCF',rebuilt], ['Difference',delta]
  ];
  if (!finite(delta)) {
    const missing = (isFcff ? [
      ['EBIT', end.ebit], ['tax rate (0–100%)', finite(end.taxRate) && end.taxRate >= 0 && end.taxRate <= 1 ? end.taxRate : null],
      ['Business plan › Projection › Year 5 D&A', end.da], ['CAPEX', end.capex], ['change in operating NWC', end.operatingNwcChange]
    ] : [['EBITDA', end.ebitda], ['CAPEX', end.capex], ['change in trade NWC', end.nwcChange], ['cash taxes', end.taxes]])
      .filter(([, value]) => !finite(value)).map(([name]) => name);
    if (!finite(seller)) missing.push('seller cash flow');
    return {label, bridge, status:'Cannot check', message:missing.length ? `Required inputs: ${missing.join(', ')}.` :
      'Opening EBIT does not reconcile to the historical accounts.'};
  }
  const review = Math.abs(delta) > Math.max(1, Math.abs(seller) * .01);
  return {label, status:review ? 'Review' : 'Within check', message:isFcff
    ? 'Rebuilt from EBIT after operating taxes, plus D&A, less CAPEX and the change in operating NWC.'
    : 'Rebuilt on the seller’s simple basis using EBITDA, CAPEX, trade NWC movement and cash taxes.',
    values:{seller, rebuilt, delta, unit:'€k'},bridge};
}

function valuationComparison(workbook, multiple) {
  const label = 'Deal or market EV / normalised EBITDA';
  const columns = ['Source','Date','Type','Company or transaction','EV / normalised EBITDA',
    'EBITDA period','Comparability notes','Comparable'];
  const referenceSheet = workbook.sheets['Valuation references'] ?? [];
  const heading = referenceSheet.findIndex(row => columns.every(name => row.includes(name)));
  const references = heading < 0 ? [] : referenceSheet.slice(heading + 1).flatMap(row => {
    const [source, date, type, name, value, period, evidence, confirmed] = columns.map(
      key => row[referenceSheet[heading].indexOf(key)]);
    const dated = typeof date === 'string' && /^\d{4}-\d{2}-\d{2}(?:$|T)/.test(date) &&
      Number.isFinite(Date.parse(date)) || finite(date) && date >= 36526 && date <= 73415;
    if (!source || !name || !evidence || !dated || !finite(value) || value <= 0 ||
        !/^(deal|transaction|market)$/i.test(String(type).trim()) ||
        !/^(ltm|latest annual)$/i.test(String(period).trim()) ||
        !/^yes$/i.test(String(confirmed).trim())) return [];
    return [{source, date: finite(date) ? new Date(Date.UTC(1899, 11, 30) + date * 86400000).toISOString().slice(0,10) : date,
      name, value}];
  });
  if (!finite(multiple) || !references.length) return {label, status:'Cannot check',
    message:!finite(multiple) ? 'A positive asking EV and reconciled positive buyer-normalised EBITDA are required.' :
      'Add dated transaction or market multiples with a confirmed normalised EBITDA basis and a source in Valuation references.',
    values:finite(multiple) ? {multiple,unit:'×'} : null};
  const highest = Math.max(...references.map(item => item.value));
  return {label, status:multiple > highest ? 'Review' : 'Within check',
    message:'The asking multiple uses the workbook’s buyer-normalised EBITDA. Verify the bridge and reference comparability.',
    values:{multiple, highest, unit:'×'}, sources:references};
}
