import {validBounds, isWideRange} from './assessment.js?v=range-axis-12';
const review = document.querySelector('#review');
const status = document.querySelector('#status');
const config = await request('/api/config');
const format = value => value == null ? '—' : typeof value === 'number' ?
  new Intl.NumberFormat('en-GB', {maximumFractionDigits: 2}).format(value) : String(value);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) node.append(child);
  return node;
}

async function request(path, init) {
  const response = await fetch(path, init);
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(result.error ?? `Request failed (${response.status}).`),
    {field:result.field});
  return result;
}

function table(headers, rows) {
  return el('div', {class:'table'}, el('table', {},
    el('thead', {}, el('tr', {}, headers.map(title => el('th', {}, title)))),
    el('tbody', {}, rows.map(row => el('tr', {}, row.map(cell => el('td', {}, cell instanceof Node ? cell : format(cell))))))));
}

function detail(title, content) { return el('details', {}, el('summary', {}, title), content); }

function chart(workbook, fields = [['revenue','Revenue'], ['ebitda','EBITDA'], ['ebit','EBIT'], ['capex','CAPEX']]) {
  const selector = el('select', {'aria-label':'Chart metric'}, fields.map(([key,label]) => el('option',{value:key},label)));
  const canvas = el('canvas', {width:900,height:245,role:'img','aria-label':'Historical and forecast finance chart'});
  function draw() {
    const points = [...workbook.actual, ...workbook.plan];
    const valid = points.filter(r => Number.isFinite(r[selector.value]));
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0,0,900,245);
    if (!valid.length) return;
    const min = Math.min(0,...valid.map(r => r[selector.value]));
    const span = Math.max(1,...valid.map(r => r[selector.value]-min));
    ctx.font = '13px sans-serif';
    for (const [index,row] of points.entries()) {
      const x = 70 + index * 780 / (points.length - 1);
      const y = 201 - (row[selector.value] - min) * 167 / span;
      ctx.fillStyle = '#243b53';
      ctx.fillText(row.year, x - 15, 225);
      if (!Number.isFinite(row[selector.value])) continue;
      ctx.fillStyle = index < workbook.actual.length ? '#1e4c78' : '#128270';
      ctx.beginPath(); ctx.arc(x,y,4,0,2*Math.PI); ctx.fill();
      ctx.fillText(format(row[selector.value]),x-15,y-11);
      if (index && Number.isFinite(points[index-1][selector.value])) {
        ctx.strokeStyle = ctx.fillStyle;
        ctx.beginPath(); ctx.moveTo(x-780/(points.length-1),201-(points[index-1][selector.value]-min)*167/span);
        ctx.lineTo(x,y); ctx.stroke();
      }
    }
  }
  selector.onchange = draw;
  draw();
  return el('div', {class:'finance-chart'}, el('label', {}, 'Chart metric ', selector),
    el('small',{class:'muted'},'Blue · historical   Green · forecast'), canvas);
}

function number(name, value, label) { return el('input',{type:'number',step:'any',name,value,'aria-label':label}); }
function score(name, value, label) {
  const feedback = name.startsWith('feedback-');
  const control = el('select',{name,'aria-label':label,required:''},
    el('option',{value:'',disabled:''},feedback?'Select':'Select concern'),
    ...[1,2,3,4,5].map(i=>el('option',{value:i},String(i))),
    feedback ? null : el('option',{value:'na'},'N/A'));
  control.value = value === null && !feedback ? 'na' : value ?? '';
  return control;
}

const peerColumns = {
  company:'Company', nace:'NACE', closingYear:'Year', observation:'Benchmark value',
  startingRevenue:'Opening revenue (€k)', closingRevenue:'Closing revenue (€k)', ebitda:'EBITDA (€k)',
  ebit:'EBIT (€k)', staffCosts:'Staff costs (€k)', materialsCosts:'Materials costs (€k)',
  employees:'Employees', capex:'CAPEX (€k)', tangibleAssets:'Tangible assets (€k)', operatingCashFlow:'Operating cash flow (€k)', inventory:'Inventory (€k)', debtors:'Total debtors (€k)', creditors:'Total creditors (€k)'
};

const metricNames = {
  growth:'Nominal revenue CAGR (%)', real_growth:'Real revenue CAGR (%)', margin:'Reported EBITDA margin (%)',
  margin_change:'EBITDA margin change (pp)', staff:'Staff cost / revenue (%)', materials:'Materials cost / revenue (%)'
};
const metricsByCheck = {
  growth:['growth','real_growth'], margin:['margin','margin_change'], staff:['staff','materials'],
  productivity:['productivity','productivity_change'], capex:['fixed_assets'], cash_flow:['operating_cash_margin'],
  adjusted_ebitda:['margin'], downside:['growth','margin']
};
const peerLimits = {
  capex:'Direct CAPEX benchmarks require reported additions or comparable cash purchases.',
  cash_flow:'Orbis operating cash flow has too few observations for a peer benchmark. The reconciliation uses the company’s workbook.',
  asking_price:'A valuation comparison requires documented, comparable market or transaction multiples from the workbook.',
  adjusted_ebitda:'Peer profitability gives context for reviewing the seller’s adjustment bridge.',
  downside:'Peer benchmarks give context for the growth and margin inputs. Returns depend on the scenario’s financing and exit assumptions.'
};

function peerDetails(token, row, mode) {
  if (!config.namedPeers) return el('small',{class:'muted'},'Company-level access is disabled for this deployment.');
  if (mode !== 'full') return el('small',{class:'muted'},'Company records require the full Orbis database.');
  const body = el('div',{class:'peer-browser'});
  const section = detail(`View ${row.count} peer companies`, body);
  section.className = 'peer-details';
  section.addEventListener('toggle', async () => {
    if (!section.open || body.dataset.loaded) return;
    body.dataset.loaded = 'true';
    body.textContent = 'Loading peer companies…';
    try {
      const groups = await request(`/api/review/${token}/peers/${row.metric}`);
      const matching = groups.find(group => group.basis === row.basis && group.group === row.group &&
        group.period === row.period && group.band === row.band);
      if (!matching?.peers?.length) { body.textContent = 'Only aggregate statistics are available.'; return; }
      const fields = Object.keys(peerColumns).filter(field => matching.peers.some(peer => peer[field] != null));
      const search = el('input',{type:'search',placeholder:'Search by company name','aria-label':'Search by company name'});
      const sort = el('select',{'aria-label':'Sort peer companies'},
        el('option',{value:'observation'},'Sort by benchmark value'),el('option',{value:'company'},'Sort by company name'));
      const results = el('div');
      const more = el('button',{type:'button',class:'secondary'},'Show 10 more');
      let limit = 10;
      function update() {
        const query = search.value.trim().toLowerCase();
        const matches = matching.peers.filter(peer => !query || peer.company?.toLowerCase().includes(query));
        matches.sort((a,b) => sort.value === 'company' ? String(a.company ?? '').localeCompare(String(b.company ?? '')) : b.observation-a.observation);
        results.replaceChildren(el('small',{class:'muted'},`${Math.min(limit,matches.length)} of ${matches.length} companies`));
        if (matches.length) results.append(table(fields.map(field=>peerColumns[field]),matches.slice(0,limit).map(peer=>
          fields.map(field => field === 'closingYear' ? String(peer[field] ?? '—') : peer[field]))));
        more.hidden = limit >= matches.length;
      }
      more.onclick = () => {limit += 10; update();};
      search.oninput = sort.onchange = () => {limit = 10; update();};
      body.replaceChildren(el('div',{class:'peer-controls'},search,sort),results,more);
      update();
    } catch (error) {
      body.textContent = error.message + ' Close and reopen to retry.';
      delete body.dataset.loaded;
    }
  });
  return section;
}

function amount(value, unit = '') {
  return value == null ? '—' : `${format(value)}${['%','×',' pp'].includes(unit) ? unit : unit ? ' ' + unit : ''}`;
}

function badge(text, tone) { return el('span',{class:`badge badge--${tone}`},text); }

function signal(row, contextOnly) {
  if (row.reference || contextOnly) return {text:'Reference only',tone:'neutral'};
  const tone = {'Red':'red','Amber':'amber','Cannot check':'missing','No percentile warning':'ok'}[row.warning] ?? 'neutral';
  if (!row.formal && tone === 'ok') return {text:'Indicative · within thresholds',tone:'neutral'};
  if (!row.formal && tone === 'missing') return {text:'Cannot check',tone};
  return {text:row.formal ? row.warning : `Indicative ${row.warning.toLowerCase()}`,tone};
}

function assessmentAxis({key,unit,seller,history,before,after,benchmark,valid,referenceBand,extraMarkers=[],revealed=false}) {
  const number = value=>typeof value === 'number' && Number.isFinite(value);
  const cuts = benchmark?.count >= 30 && [10,25,50,75,90].every(cut=>number(benchmark.percentiles?.[cut]))
    ? [10,25,50,75,90] : [];
  const ranges = [['BEFORE',before],['AFTER',after]].filter(([,range])=>range &&
    number(range.minimum) && number(range.maximum) && range.minimum<=range.maximum);
  const values = [seller,history,...extraMarkers.map(marker=>marker[1]),...(referenceBand?.values ?? []),...ranges.flatMap(([,r])=>[r.minimum,r.maximum]),
    ...cuts.map(cut=>benchmark.percentiles[cut])].filter(number);
  const box = el('div',{class:'range-visual'});
  const low=values.length ? Math.min(...values) : 0, high=values.length ? Math.max(...values) : 0;
  const x = value=>low===high ? 465 : 220+(value-low)/(high-low)*490;
  const svgNode=(tag,attrs,text)=>{const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
    Object.entries(attrs).forEach(([name,value])=>node.setAttribute(name,value)); if (text) node.textContent=text; return node;};
  const svg=svgNode('svg',{viewBox:'0 0 760 166',role:'img','aria-label':
    `Assessment axis for ${key}. Values use ${unit}. Investor ranges are not classified.`});
  const barY = 69;
  const tickLabelY = 96;
  if (cuts.length) {
    const lower=['staff','materials','other_costs','nwc'].includes(benchmark.metric);
    const ref=!benchmark.formal;
    const amber=x(benchmark.percentiles[lower?25:75]), red=x(benchmark.percentiles[lower?10:90]);
    const sections=ref?[[200,730,'reference']]:lower?[[200,red,'red'],[red,amber,'amber'],[amber,730,'normal']]:
      [[200,amber,'normal'],[amber,red,'amber'],[red,730,'red']];
    sections.forEach(([a,b,tone])=>svg.append(svgNode('rect',{x:a,y:69,width:b-a,height:12,class:`zone-${tone}`})));
    const labelPositions = [];
    cuts.forEach((cut,index)=>{
      const at=x(benchmark.percentiles[cut]);
      const labelX=Math.min(730-(cuts.length-1-index)*58,Math.max(at,(labelPositions.at(-1) ?? 142)+58));
      labelPositions.push(labelX);
      const y=tickLabelY+index%2*23;
      svg.append(svgNode('line',{x1:at,x2:at,y1:barY,y2:83,class:'peer-tick'}));
      if (labelX!==at) svg.append(svgNode('line',{x1:at,x2:labelX,y1:83,y2:y-10,class:'tick-guide'}));
      svg.append(svgNode('text',{x:labelX,y,'text-anchor':'middle',class:'axis-cut'},`P${cut}`),
        svgNode('text',{x:labelX,y:y+12,'text-anchor':'middle',class:'axis-value'},format(benchmark.percentiles[cut])));
    });
  } else if (values.length) {
    const ticks = [...new Set([low,(low+high)/2,high])];
    svg.append(svgNode('line',{x1:220,x2:710,y1:69,y2:69,class:'peer-tick'}));
    ticks.forEach(value=>{
      svg.append(svgNode('line',{x1:x(value),x2:x(value),y1:69,y2:75,class:'peer-tick'}),
        svgNode('text',{x:x(value),y:92,'text-anchor':'middle',class:'axis-value'},format(value)));
    });
  }
  if (referenceBand) {
    const [lo,hi]=referenceBand.values;
    const y=revealed ? 164 : 96, a=x(lo), b=x(hi);
    svg.append(svgNode('line',{x1:a,x2:b,y1:y,y2:y,class:'range-history'}),
      svgNode('circle',{cx:a,cy:y,r:3,class:'range-history-dot'}),
      svgNode('circle',{cx:b,cy:y,r:3,class:'range-history-dot'}),
      svgNode('text',{x:185,y:y+4,'text-anchor':'end',class:'axis-value'},`HISTORY ${format(lo)}–${format(hi)}`));
  }
  if (revealed && !cuts.length) {
    svg.append(svgNode('text',{x:465,y:114,'text-anchor':'middle',class:'axis-value'},
      'Peer percentiles unavailable for this metric'));
  }
  if (!values.length) {
    svg.append(svgNode('text',{x:380,y:40,'text-anchor':'middle',class:'axis-value'},'No numerical values available'));
  }

  [['Seller',seller],['History',history],...extraMarkers].filter(([,value])=>number(value)).forEach(([label,value],index)=>{
    const at=x(value);
    const labelY=12+index*12;
    svg.append(svgNode('line',{x1:at,x2:at,y1:50,y2:68,class:label==='Seller'?'marker-forecast':'marker-history'}),
      svgNode('text',{x:Math.max(90,Math.min(690,at)),y:labelY,'text-anchor':'middle',class:label==='Seller'?'label-forecast':'label-history'},
        `${label} ${format(value)}`));
  });
  ranges.forEach(([name,range],i)=>{
    const y=(revealed ? 193 : 104)+i*29, a=x(range.minimum), b=x(range.maximum);
    svg.append(svgNode('line',{x1:a,x2:b,y1:y,y2:y,class:name==='BEFORE'?'range-before':'range-after'}),
      svgNode('circle',{cx:a,cy:y,r:3,class:name==='BEFORE'?'range-before-dot':'range-after-dot'}),
      svgNode('circle',{cx:b,cy:y,r:3,class:name==='BEFORE'?'range-before-dot':'range-after-dot'}),
      svgNode('text',{x:185,y:y+4,'text-anchor':'end',class:'axis-value'},
        `${name} ${format(range.minimum)}–${format(range.maximum)}`));
  });
  svg.setAttribute('viewBox',`0 0 760 ${revealed ? 238 : 125}`);
  const legend=cuts.length ? `${benchmark.reference?'Supplementary':benchmark.formal?'Formal':'Indicative'} Orbis peer cohort · ${benchmark.description ?? benchmark.group ?? ''} · €${benchmark.band ?? '—'} · ${benchmark.basis ?? 'basis unavailable'} · ${benchmark.count} companies · ${benchmark.period}` :
    benchmark ? 'Peer percentile distribution unavailable (minimum 30 companies).' : referenceBand ? `${referenceBand.label} · company workbook · neutral historical evidence` : 'Company values and investor range · no comparable benchmark band';
  box.append(el('div',{class:'benchmark-axis-scroll',tabindex:'0'},svg),el('small',{class:'muted'},`${unit} · ${legend}`));
  if (!valid) box.append(el('small',{class:'muted'},'Complete a valid range to display it.'));
  return box;
}

function benchmarkCard(data, key, row, showChart = true) {
  const {analysis} = data;
  const adjustment = key === 'adjusted_ebitda';
  const downside = key === 'downside';
  const contextOnly = adjustment || downside;
  const status = signal(row, contextOnly);
  const title = row.reference?.label ?? metricNames[row.metric] ?? row.metric;
  const {count} = row;
  const isGrowth = key === 'growth';
  const growth = data.growthPriceContext;
  const real = row.metric === 'real_growth';
  const historyGrowth = real ? growth?.real : growth?.nominal;
  const lowerTail = ['staff','materials','other_costs','nwc'].includes(row.metric);
  const breach = ['red','amber'].includes(status.tone)
    ? lowerTail ? (status.tone === 'red' ? 10 : 25) : (status.tone === 'red' ? 90 : 75)
    : null;
  const historical = row.metric === 'productivity_change' ? null : analysis.caseReferences[row.metric];
  const scenario = data.finalScenario ?? analysis.projected;
  const comparison = adjustment
    ? `Latest actual margins · Reported ${amount(analysis.caseReferences.reportedMargin,'%')} · Seller-adjusted ${amount(analysis.caseReferences.adjustedMargin,'%')}`
    : downside ? `Scenario input · ${amount(scenario.values[row.metric],'%')}`
    : row.metric === 'productivity_change' ? `Seller five-year change · ${amount(data.values.productivity_change,'%')}`
    : row.reference && historical != null ? `Latest company actual · ${amount(historical,row.metric === 'productivity' ? '€k per employee' : '%')}`
    : !row.reference ? `Seller’s plan · ${amount(data.values[row.metric],row.metric === 'margin_change' ? ' pp' : '%')}` : null;
  const last = data.companyFinancials?.filter(period=>period.period==='Actual').at(-1);
  const historyByMetric = {growth:growth?.nominal,real_growth:growth?.real,margin:analysis.caseReferences.reportedMargin,
    staff:last?.staff,materials:last?.materials,productivity:analysis.caseReferences.productivity,
    fixed_assets:analysis.caseReferences.fixed_assets};
  const unit = row.metric === 'productivity' ? '€k/employee' : row.metric === 'margin_change' ? ' pp' : '%';
  const forecast = adjustment || ['fixed_assets','nwc','operating_cash_margin'].includes(row.metric)
    ? null : downside ? scenario.values[row.metric] : data.values[row.metric];
  const historicalValues = data.companyFinancials.filter(period=>period.period==='Actual')
    .map(period=>period[row.metric === 'margin' ? 'EBITDA margin' : row.metric]).filter(Number.isFinite);
  const referenceBand = historicalValues.length > 1 ? {label:'Historical range',
    values:[Math.min(...historicalValues),Math.max(...historicalValues)]} : null;
  const markers = adjustment ? [['Adjusted',analysis.caseReferences.adjustedMargin,14]] :
    downside ? [['Scenario',forecast,14]] : [];
  const basis = row.formal ? null : row.fallback === 'NACE division' ? 'Indicative accounting comparison.' :
    'The fallback cohort provides indicative context.';
  return el('div',{class:`finding finding--${status.tone}`},
    el('div',{class:'finding-heading'},el('h4',{},title),badge(status.text,status.tone)),
    comparison && el('p',{class:'comparison-value'},comparison,
      breach ? ` · ${lowerTail ? 'Below' : 'Above'} P${breach}` : null),
    row.reference && el('p',{class:'muted'},row.reference.note),
    row.limitations?.length && el('p',{class:'muted'},row.limitations.join(' ') + ' Excluded from the primary threshold evaluation.'),
    el('p',{class:'sample'},`${row.description ?? row.group} · €${row.band} · ${row.basis} · ${row.period} · ${count} peers`),
    showChart ? assessmentAxis({key:title,unit,seller:contextOnly ? null : forecast,
      history:historyByMetric[row.metric],benchmark:contextOnly ? {...row,reference:true} : row,
      extraMarkers:markers,referenceBand,valid:true,revealed:true}) : null,
    isGrowth && growth ? el('p',{class:'muted'},
      `Company CAGR ${growth.opening}–${growth.closing}: ${amount(historyGrowth,'%')}. `,
      real ? `Historical and peer growth are adjusted using German Destatis CPI (${growth.baseYear} = 100). Seller real growth uses the stated annual inflation assumption of ${amount(growth.forecastInflation,'%')}.` : '') : null,
    el('small',{class:'muted'},`${row.fallback}${basis ? ' · ' + basis : ''}`),
    peerDetails(data.token,row,data.benchmarks.mode));
}

function internalCard(item) {
  const tone = item.status === 'Review' ? 'review' : item.status === 'Cannot check' ? 'missing' : 'neutral';
  const labels = {planned:'Year 5 plan',low:'History low',high:'History high',seller:'Seller',rebuilt:'Rebuilt',
    delta:'Difference',multiple:'Asking multiple',highest:'Highest reference',irr:'Scenario IRR',target:'Investor target'};
  const entries = Object.entries(item.values ?? {}).filter(([key])=>key !== 'unit');
  return el('div',{class:`finding finding--${tone}`},
    el('div',{class:'finding-heading'},el('h4',{},item.label),badge(item.status,tone)),
    el('p',{},item.message),
    entries.length ? el('dl',{class:'percentiles'},entries.map(([key,value])=>
      el('div',{},el('dt',{},labels[key] ?? key),el('dd',{},amount(value,item.values.unit))))) : null,
    item.items?.length ? el('ul',{},item.items.map(text=>el('li',{},text))) : null,
    item.sources?.length ? detail('Reference transactions or market evidence',
      table(['Company or deal','Date','Source','Multiple (×)'],item.sources.map(r=>[r.name,r.date,r.source,r.value]))) : null);
}

function downsideFinding(scenario) {
  const hasTarget = Number.isFinite(scenario.targetGap);
  const target = hasTarget ? (scenario.targetGap < 0 ? 'Below target' : 'Target met') : 'Target comparison unavailable';
  const review = Boolean(scenario.notices?.length);
  return {label:'Investor return target', status:review || (hasTarget && scenario.targetGap < 0) ? 'Review' :
    hasTarget ? 'Target met' : 'Cannot check',
    message: `${target}. ${review ? 'Scenario plausibility: review the flagged assumptions. ' : ''}${
      hasTarget ? '' : scenario.gap ?? 'Enter the required return and valid scenario assumptions.'}`.trim(),
    values:scenario.irr == null ? null : {irr:scenario.irr,target:scenario.values.target,unit:'%'}};
}

function answerCard(key, label, title, answer, locked) {
  const {minimum, maximum, concern} = answer ?? {};
  return el('div',{class:'answer'},
    el('h4',{},title),
    locked ? el('dl',{class:'answer-values'},el('div',{},el('dt',{},'Range'),
      el('dd',{},minimum == null ? '—' : `${format(minimum)} – ${format(maximum)}`)),
      el('div',{},el('dt',{},'Concern'),el('dd',{},concern == null ? 'N/A' : `${concern} / 5`))) :
      el('div',{class:'answer-inputs'},
        el('label',{},'Min ('+(config.labels.find(([id])=>id===key)?.[2] ?? '')+')',number(key+'-min',minimum,label+' minimum')),
        el('label',{},'Max ('+(config.labels.find(([id])=>id===key)?.[2] ?? '')+')',number(key+'-max',maximum,label+' maximum')),
        el('label',{},'Concern',score(key+'-score',concern,label+' concern'))));
}

function companyReview(data) {
  const panel = el('section',{class:'company-review',id:'company-financial-review'});
  const header = el('div',{class:'company-review-header'},el('h2',{},'Company Financial Review'),
    el('p',{class:'muted'},data.workbook.profile.Company ?? 'Uploaded workbook'));
  const all = data.companyFinancials;
  const actual = all.filter(row=>row.period === 'Actual');
  const latest = actual.at(-1), forecast = all.at(-1);
  header.append(el('div',{class:'finance-highlights'},
    [['Latest revenue',latest.revenue,'€k'],['Year 5 revenue',forecast.revenue,'€k'],
      ['Latest EBITDA margin',latest['EBITDA margin'],'%'],['Year 5 EBITDA margin',forecast['EBITDA margin'],'%']]
      .map(([label,value,unit])=>el('div',{},el('small',{},label),el('strong',{},amount(value,unit))))));
  panel.append(header);
  const views = [
    ['Performance',[['revenue','Revenue (€k)'],['ebitda','EBITDA (€k)'],['EBITDA margin','EBITDA margin (%)']]],
    ['Operating costs',[['staff','Staff / revenue (%)'],['materials','Materials / revenue (%)'],['other','Other operating costs / revenue (%)']]],
    ['Cash and working capital',[['cashFlow','Free cash flow (€k)'],['nwc','Trade NWC (€k)'],['capex','CAPEX (€k)'],
      ['cashOperating','Historical operating cash flow (€k)'],['cashInvesting','Historical investing cash flow (€k)']]],
    ['Balance sheet and debt',[['assets','Total assets (€k)'],['cash','Cash (€k)'],['bankDebt','Bank debt (€k)'],['debt','Net debt incl. debt-like items (€k)']]]
  ];
  for (const [title,fields] of views) {
    const wide = chart({actual,plan:all.slice(actual.length)},fields);
    const tableRows = all.map(row=>[String(row.year),row.period,...fields.map(([key])=>row[key])]);
    const note = title === 'Cash and working capital' ?
      'Historical free cash flow uses operating plus investing cash flow. The forecast shows the seller’s simple free cash flow basis.' : null;
    const block = detail(title,el('div',{},note ? el('p',{class:'muted'},note) : null,
      wide,table(['Year','Period',...fields.map(([,label])=>label)],tableRows)));
    block.className = 'financial-detail';
    panel.append(block);
  }
  const assumptions = data.workbook.sheets['Business plan'].slice(0,
    data.workbook.sheets['Business plan'].findIndex(row=>row[0] === 'Projection')).slice(3);
  panel.append(detail('Forecast assumptions and reconciliation',el('div',{},
    table(['Assumption','Latest actual',...data.workbook.plan.map(row=>String(row.year))],assumptions.slice(1)),
    ...(data.workbook.findings.length ? [el('ul',{},data.workbook.findings.map(item=>el('li',{},item)))] :
      [el('p',{},'The workbook checks reported no reconciliation issues.')]))));
  return panel;
}

function assessmentFinding(key, data, primary, benchmarks) {
  const {values,analysis} = data;
  if (key === 'growth') {
    const history = analysis.historicalGrowth;
    const realHistory = data.growthPriceContext?.real;
    const compare = (name, forecast, actual) => Number.isFinite(forecast) && Number.isFinite(actual)
      ? `${name} growth ${forecast>actual?'rises':forecast<actual?'falls':'is unchanged'} from ${amount(actual,'%')} historically to ${amount(forecast,'%')} in the forecast.` : '';
    const parts = [compare('Nominal',values.growth,history),compare('Inflation-adjusted',values.real_growth,realHistory)];
    if (values.real_growth>realHistory && Number.isFinite(realHistory))
      parts.push('Ask the seller what supports the improvement in real growth.');
    for (const [metric,label] of [['growth','Nominal'],['real_growth','Real']]) {
      const row = primaryPeer(benchmarks,metric);
      if (!row || row.warning === 'Cannot check') continue;
      const threshold = row.warning==='Red'?90:row.warning==='Amber'?75:null;
      parts.push(`${label}: ${threshold ? 'above P'+threshold+' ('+amount(row.percentiles[threshold],'%')+')' :
        'at or below P75 ('+amount(row.percentiles[75],'%')+')'} in the ${row.formal?'formal':'indicative'} peer group.`);
    }
    return parts.filter(Boolean).join(' ') || 'Comparable growth figures are unavailable.';
  }
  if (key === 'margin') {
    const high = primary?.values?.high;
    const peer = benchmarks.find(row=>row.metric==='margin');
    const parts = [];
    if (Number.isFinite(high) && values.margin>high) parts.push(`Forecast margin of ${amount(values.margin,'%')} exceeds the historical maximum of ${amount(high,'%')}.`);
    if (peer?.warning === 'Red') parts.push(`The forecast exceeds ${peer.formal?'the':'indicative'} peer P90 of ${amount(peer.percentiles[90],'%')}.`);
    else if (peer?.warning === 'Amber') parts.push(`It exceeds ${peer.formal?'the':'indicative'} peer P75 of ${amount(peer.percentiles[75],'%')}.`);
    if (parts.length) return parts.join(' ');
  }
  if (key === 'staff') {
    const impact = analysis.costSavings;
    const savings = Number.isFinite(impact) ? ` Combined EBITDA impact: ${impact>0?'+':''}${amount(impact,'€k')} vs the latest historical cost shares at Year 5 sales.` :
      ' The combined EBITDA impact needs historical and Year 5 figures for all three cost categories.';
    return `Assessed figure: combined staff, materials and other operating expenses / revenue (${amount(values.operating_costs,'%')}).${savings}`;
  }
  if (key === 'productivity' && Number.isFinite(values.productivity_change)) {
    const delta = values.productivity_change;
    return delta === 0 ? 'Forecast productivity matches the latest historical figure.' :
      `Forecast productivity is ${amount(Math.abs(delta),'%')} ${delta>0?'above':'below'} the latest historical figure.`;
  }
  if (key === 'capex' || key === 'nwc') {
    const statements = (analysis.internal[key] ?? []).filter(item=>Number.isFinite(item.values?.planned)).map(({label,values:v})=>
      `${label} is ${amount(v.planned,v.unit)}, ${v.planned<v.low?'below':v.planned>v.high?'above':'within'} the historical range of ${amount(v.low,v.unit)}–${amount(v.high,v.unit)}.`);
    if (key === 'capex' && statements.length) statements.push('Review maintenance, expansion spending and spare capacity against forecast growth.');
    if (key === 'nwc') {
      const changes = analysis.nwc.map(row=>row.change);
      if (changes.every(Number.isFinite)) {
        const cash = changes.reduce((total,value)=>total+value,0);
        statements.push(`Annual changes total ${amount(Math.abs(cash),'€k')} of ${cash>=0?'cash use':'cash release'} across the plan.`);
      }
    }
    if (statements.length) return statements.join(' ');
  }
  if (key === 'cash_flow' && primary?.values && primary.status === 'Within check') {
    const basis = primary.label.includes('FCFF') ? 'FCFF' : 'simple cash flow';
    const delta = primary.values.delta;
    return `Seller ${basis} reconciles — ${Math.abs(delta)<.005 ? '€0' : amount(delta,'€k')} difference. Review the assumptions underlying the cash flows.`;
  }
  if (key === 'asking_price' && Number.isFinite(analysis.valuation.buyer)) {
    return `Asking EV is ${amount(analysis.valuation.buyer,'×')} buyer-normalised EBITDA. ${primary?.sources?.length ? 'Market references are shown in the details.' : 'Market benchmark unavailable.'}`;
  }
  return primary?.message ?? (benchmarks[0] ? metricNames[benchmarks[0].metric] ?? benchmarks[0].reference?.label :
    'No eligible comparable evidence.');
}

function adjustmentEvidence(item, side) {
  if (!Number.isFinite(item.value)) return 'Amount missing';
  if (item.value === 0) return 'No adjustment in latest year';
  const explanation = String(item.explanation ?? '').trim();
  const documented = /\b(documented|invoice file|schedule shows|supported by)\b/i.test(explanation);
  const recurring = item.repeated || /salary|salaries|payroll|rent/i.test(item.name);
  if (!explanation) return recurring ? 'Recurring · unsupported' : 'Unsupported';
  if (side === 'buyer' && item.value < 0 && recurring) return 'Recurring cost normalisation · verify amount';
  if (documented && side === 'buyer' && /absorb|without additional headcount/i.test(explanation))
    return 'Task allocation cited · verify workload and handover';
  if (documented) return recurring ? 'Recurring · documentation cited' : 'Documentation cited';
  if (side === 'buyer' && /accepted as|shows that|adjusted/i.test(explanation)) return recurring
    ? 'Recurring · buyer justification stated' : 'Buyer justification stated';
  return recurring ? 'Recurring · verify justification' : 'Explanation supplied · evidence unverified';
}

function primaryPeer(rows, metric) {
  const candidates = rows.filter(row=>row.metric===metric && !row.reference);
  return candidates.find(row=>row.formal) ?? candidates[0] ?? null;
}

function render(data) {
  const {workbook,stage} = data;
  localStorage.setItem('investment-review',data.token);
  const worksheets = Object.entries(workbook.sheets);
  const picker = el('select',{'aria-label':'Worksheet'},worksheets.map(([name])=>el('option',{value:name},name)));
  picker.value = 'P&L';
  const sheetView = el('div');
  const showWorksheet = () => {
    const rows = workbook.sheets[picker.value];
    const axis = rows.find(row=>['Financial year','31 December','Projection'].includes(row[0]));
    const header = axis ? ['Line item',...axis.slice(1).map(format)] : ['Line item',...Array.from(
      {length:Math.max(...rows.map(row=>row.length))-1},(_,i)=>'Column '+(i+2))];
    sheetView.replaceChildren(table(header,rows.filter(row=>row!==axis)));
  };
  picker.onchange = showWorksheet;
  showWorksheet();
  const actualCount = workbook.actual.length;
  const trends = chart({actual:data.companyFinancials.slice(0,actualCount),plan:data.companyFinancials.slice(actualCount)},
    [['revenue','Revenue (€k)'],['ebitda','EBITDA (€k)'],['EBITDA margin','EBITDA margin (%)'],
     ['staff','Staff cost / revenue (%)'],['materials','Materials / revenue (%)'],['capex','CAPEX (€k)'],
     ['nwc','Trade working capital (€k)'],['cashFlow','Free cash flow (€k)'],['debt','Net debt (€k)']]);
  const workbookPanel = el('section',{class:'workbook-panel'},
    el('h2',{},'Review financials'),el('p',{class:'muted'},workbook.profile.Company ?? 'Uploaded workbook'),
    el('label',{class:'worksheet-control'},'Worksheet',picker),sheetView,
    el('h3',{},'Financial chart'),trends);
  const form = el('form');
  const prior = data.pending ?? data.after ?? data.before;
  const scenario = data.finalScenario ?? data.analysis?.projected;
  const isBefore = stage === 'before';
  const isComplete = stage === 'complete';
  const summaryRows = [];
  const cards = config.labels.map(([key,label,unit], i) => {
    const metrics = metricsByCheck[key] ?? [key];
    const benchmarks = data.benchmarks?.rows.filter(item => metrics.includes(item.metric)) ?? [];
    const findings = data.analysis?.internal?.[key] ?? [];
    const internal = key === 'downside' && scenario ? [downsideFinding(scenario)] : findings;
    const contextOnly = ['adjusted_ebitda','downside'].includes(key);
    const mainMetric = {growth:'growth',margin:'margin',staff:'staff',productivity:'productivity',capex:'fixed_assets',nwc:'nwc',cash_flow:'operating_cash_margin',adjusted_ebitda:'margin',downside:'growth'}[key];
    const primaryRow = primaryPeer(benchmarks,mainMetric);
    const tones = primaryRow?.primaryThresholdEligible ? [signal(primaryRow, contextOnly).tone] : [];
    const priority = tones.includes('red') ? 'red' : tones.includes('amber') ? 'amber' :
      internal.some(item=>item.status === 'Review') ? 'review' : null;
    const formalSignal = benchmarks.some(row=>row.formal && signal(row,contextOnly).tone === priority);
    const marker = priority ? badge(priority === 'red' || priority === 'amber'
      ? formalSignal ? `${priority === 'red' ? 'Red' : 'Amber'} warning` : `Indicative ${priority} signal`
      : 'Review company data',priority) : null;
    const headline = key === 'asking_price' ? 'Asking EV' : key === 'downside' ? 'Seller scenario not provided' : config.assessmentMetrics[key];
    const value = key === 'staff' ? data.values.operating_costs : key === 'downside' ? null : data.values[key];
    const previousAnswer = data.before?.answers[key];
    const currentAnswer = prior?.answers[key];
    const legacyCostRange = answer => key === 'staff' && answer && !answer.basis && answer.minimum != null;
    const primary = internal.find(item=>item.status === 'Review') ?? internal[0];
    const signalRow = primaryRow;
    const contextMetrics = {growth:['real_growth'],staff:['staff','materials','other_costs'],capex:['fixed_assets'],nwc:['nwc'],
      cash_flow:['operating_cash_margin'],adjusted_ebitda:['margin'],downside:['growth','margin']};
    const contextCharts = (isBefore ? [] : contextMetrics[key] ?? []).flatMap(metric=>{
      const row = primaryPeer(benchmarks,metric) ?? benchmarks.find(item=>item.metric===metric);
      return row ? [row] : [];
    });
    if (!isBefore) {
      const evidence = primaryRow?.primaryThresholdEligible ? primaryRow : null;
      const evidenceStatus = evidence ? signal(evidence,contextOnly) : null;
      const valuationAvailable = key === 'asking_price' && Number.isFinite(data.analysis.valuation.buyer);
      const labelText = valuationAvailable && primary?.status === 'Cannot check' ? 'Multiple calculated' : primary?.status ?? 'Cannot check';
      summaryRows.push([el('a',{href:`#check-${key}`},`${i+1}. ${label}`),
        evidence ? badge(evidenceStatus.text,evidenceStatus.tone) : badge(labelText,
          primary?.status === 'Review' ? 'review' : labelText === 'Cannot check' ? 'missing' : 'neutral'),
        evidence ? `Orbis · ${evidence.count} peers` : 'Company workbook',
        assessmentFinding(key,data,primary,benchmarks)]);
    }
    const status = !isBefore && key === 'asking_price' && Number.isFinite(data.analysis.valuation.buyer) && !marker
      ? badge('Multiple calculated','neutral') : !isBefore && !marker && !benchmarks.length && internal.every(item=>item.status === 'Cannot check')
      ? badge('Cannot check','missing') : marker;
    const body = el('article',{class:`check-card${priority ? ' check-card--'+priority : ''}`,id:`check-${key}`},
      el('div',{class:'check-heading'},el('div',{},el('span',{class:'check-number'},String(i+1).padStart(2,'0')),
        el('h3',{},label)),status),
      el('div',{class:'check-inputs'},
        el('div',{class:'seller-value'},el('small',{class:'metric-caption'},headline),el('strong',{},amount(value,unit))),
        !isBefore ? answerCard(key,label,legacyCostRange(previousAnswer)?'Saved BEFORE · staff costs only':'Saved BEFORE',previousAnswer,true) : null,
        answerCard(key,`${config.assessmentMetrics[key]} (${unit})`,isBefore ? 'Your BEFORE assessment' : isComplete ? 'Saved AFTER' : 'Your AFTER assessment',
          !isComplete && legacyCostRange(currentAnswer) ? {...currentAnswer,minimum:null,maximum:null} : currentAnswer,isComplete)));
    if (!isComplete) {
      const explanation = el('div',{class:'range-notice',hidden:''});
      const title = el('strong');
      const message = el('p',{'aria-live':'polite'});
      const reasonInput = el('textarea',{name:key+'-reason',maxlength:500,rows:2},prior?.answers[key]?.reason ?? '');
      const note = detail('Assessment notes (optional)',el('label',{},'Evidence or assumptions',reasonInput));
      note.className = 'assessment-note';
      explanation.append(title,message);
      body.append(note);
      const bounds = ['min','max'].map(name=>body.querySelector(`[name="${key}-${name}"]`));
      const update = () => {
        const [minimum,maximum] = bounds.map(input=>input.value === '' ? null : input.valueAsNumber);
        const invalid = bounds.some(input=>input.validity.badInput) || !validBounds(key,minimum,maximum);
        explanation.hidden = !invalid;
        explanation.classList.toggle('range-notice--invalid',invalid);
        title.textContent = 'Check range inputs';
        const text = invalid ? 'Enter both bounds in the stated units, with the minimum at or below the maximum, or leave both blank.' : '';
        if (message.textContent !== text) message.textContent = text;
        bounds.forEach(input=>{
          input.classList.toggle('range-bound--invalid',invalid);
          input.setAttribute('aria-invalid',String(invalid));
        });
      };
      body.append(explanation);
      body.addEventListener('input',update);
      update();
    }
    const downsideReport = el('div',{class:'downside-report'});
    if (!isBefore) {
      const content = el('div',{class:'check-findings'});
      if (!primaryRow?.primaryThresholdEligible) content.append(el('p',{class:'muted'},
        primaryRow?.limitations?.join(' ') || data.benchmarks?.limitation));
      content.append(el('p',{class:'seller-question'},el('strong',{},'Ask the seller '),data.analysis.questions[key]));
      if (internal.length) content.append(el('div',{class:'findings-grid'},internal.map(internalCard)));
      if (peerLimits[key] && (benchmarks.length || key === 'cash_flow' || key === 'asking_price'))
        content.append(el('p',{class:'muted'},peerLimits[key]));
      if (benchmarks.length) {
        const supplemental = detail('Additional benchmark evidence',el('div',{class:'findings-grid'},
          benchmarks.map(row=>benchmarkCard(data,key,row,!contextCharts.includes(row)))));
        content.append(supplemental);
      }
      else if (!internal.length) content.append(badge('No eligible peer reference','missing'));
      if (key === 'staff') content.prepend(el('p',{},'Baseline cost = latest actual cost share × Year 5 sales. EBITDA impact = baseline cost less Year 5 cost.'),
        table(['Category','Historical share (%)','Year 5 share (%)','Baseline (€k)','Year 5 cost (€k)','EBITDA impact (€k)'],
          [...data.analysis.costBridge.map(row=>[row.label,row.historicalShare,row.plannedShare,row.baseline,row.planned,row.impact]),
           ['Combined',null,data.values.operating_costs,null,null,data.analysis.costSavings]]));
      if (key === 'productivity') {
        const opening=workbook.actual.at(-1), plan=workbook.plan.at(-1);
        content.prepend(table(['Metric','Latest actual','Year 5'],[['Revenue (€k)',opening.revenue,plan.revenue],['Headcount',opening.employees,plan.employees]]),
          el('p',{},data.analysis.capacityEvidence ?? 'The workbook has no identified capacity evidence. Verify spare capacity, staffing and shifts.'));
      }
      if (key === 'capex') {
        const ratios = workbook.actual.filter(row=>Number.isFinite(row.capex) && row.depreciation>0)
          .map(row=>row.capex/row.depreciation);
        content.prepend(el('h4',{},'CAPEX / depreciation · company evidence'),
          assessmentAxis({key:'CAPEX / depreciation',unit:'×',seller:data.analysis.capexDepreciation,
            history:ratios.at(-1),referenceBand:ratios.length ? {label:'Historical CAPEX / depreciation',
              values:[Math.min(...ratios),Math.max(...ratios)]} : null,valid:true,revealed:true}),
          el('p',{class:'muted'},'Compare planned investment with maintenance needs, production capacity and forecast growth. Tangible fixed assets are a separate balance-sheet measure, not CAPEX.'));
      }
      if (key === 'nwc') content.prepend(table(['Year','Trade NWC (€k)','Cash impact (€k)'],
        data.analysis.nwc.map(row=>[String(row.year),row.balance,Number.isFinite(row.change)? -row.change:null])));
      if (key === 'cash_flow' || key === 'nwc') {
        content.append(detail('Trade and operating working capital reconciliation',el('div',{},
          el('p',{},'Trade NWC uses inventory plus trade receivables less trade payables. Operating NWC can include additional operating balances. A difference is unexplained unless its components are supplied.'),
          table(['Year','Trade NWC change (€k)','Operating NWC change (€k)','Difference (€k)','Operating cash impact (€k)'],
            data.analysis.operatingNwc.map(row=>[String(row.year),row.trade,row.operating,row.unexplained,row.cashImpact])))));
      }
      if (key === 'cash_flow' && internal[0]?.bridge) content.append(table(['Cash-flow bridge','€k'],internal[0].bridge));
      if (key === 'adjusted_ebitda') {
        const {seller,buyer} = data.analysis.adjustments;
        const difference = (a,b) => a != null && b != null ? a-b : null;
        content.prepend(table(['EBITDA bridge','€k'],[
          ['Reported EBITDA',seller.reported],['Seller adjustments',difference(seller.value,seller.reported)],
          ['Seller-adjusted EBITDA',seller.value],['Buyer adjustments vs seller',difference(buyer.value,seller.value)],
          ['Buyer-normalised EBITDA',buyer.value]]));
        content.append(detail('Adjustment evidence',table(['Bridge','Adjustment','€k','Evidence status','Workbook explanation'],
          Object.entries(data.analysis.adjustments).flatMap(([side,result])=>result.items.map(item=>[side,item.name,item.value,
            adjustmentEvidence(item,side),item.explanation])))));
      }
      if (key === 'asking_price') {
        const {seller,buyer} = data.analysis.adjustments;
        content.prepend(table(['EBITDA denominator','EBITDA (€k)','Asking EV (€k)','EV / EBITDA (×)'],
          [['Reported',seller.reported,value,data.analysis.valuation.reported],
           ['Seller-adjusted',seller.value,value,data.analysis.valuation.seller],
           ['Buyer-normalised · used for market comparison',buyer.value,value,data.analysis.valuation.buyer]]));
      }
      if (key === 'downside' && scenario) {
        const years = scenario.values.years;
        const exit = Number.isInteger(years) && years > 0
          ? `Year ${years} exit (${workbook.actual.at(-1).year+years})` : 'Exit';
        downsideReport.append(table(['Downside result','Value'],[[`${exit} revenue (€k)`,scenario.exitRevenue],
          [`${exit} EBITDA (€k)`,scenario.exitEbitda],['Exit EV (€k)',scenario.exitEv],['Exit equity proceeds (€k)',scenario.exitEquity],
          ['MOIC (×)',scenario.moic],['IRR (%)',scenario.irr],['Required return (%)',scenario.values.target],
          ['IRR less required return (pp)',scenario.targetGap]]));
        downsideReport.append(table(['Scenario assumption','Investor BEFORE','Investor AFTER'],[
          ['Entry EV from workbook (€k)',data.analysis.entryEv,data.analysis.entryEv], ...Object.entries(config.scenarioFields)
            .map(([field,label])=>[label,data.analysis.projected.values[field],isComplete ? scenario.values[field] : null])]));
        if (isComplete) downsideReport.append(table(['Investor return','BEFORE','AFTER'],[
          ['MOIC (×)',data.analysis.projected.moic,scenario.moic],['IRR (%)',data.analysis.projected.irr,scenario.irr],
          ['IRR less required return (pp)',data.analysis.projected.targetGap,scenario.targetGap],
          ['Return target',Number.isFinite(data.analysis.projected.targetGap) ? data.analysis.projected.targetGap >= 0 ? 'Met' : 'Below target' : 'Unavailable',
            Number.isFinite(scenario.targetGap) ? scenario.targetGap >= 0 ? 'Met' : 'Below target' : 'Unavailable'],
          ['Scenario plausibility',data.analysis.projected.notices?.length ? 'Review flagged assumptions' : '—',
            scenario.notices?.length ? 'Review flagged assumptions' : '—']]));
        const bridge = scenario.entryBridge;
        if (bridge) downsideReport.append(table(['Entry bridge','€k'],[
          ['Asking enterprise value',bridge.entryEv],['Target net debt',bridge.targetNetDebt],
          ['Implied equity purchase price',bridge.impliedPurchaseEquity],['Equity purchase price used',bridge.purchasePrice],
          ['Price difference',bridge.priceDifference],['Sponsor equity',bridge.equity],['Acquisition debt',bridge.entryDebt],
          ['Transaction costs',bridge.transactionCosts],['Total funding',bridge.funding],['Total uses',bridge.uses],
          ['Funding less uses',bridge.entryReconciliation]]));
        if (scenario.gap) downsideReport.append(el('p',{class:'muted'},scenario.gap));
        if (bridge?.entryReconciliation == null) downsideReport.append(el('p',{class:'muted'},'The financing bridge needs a purchase price, acquisition debt and transaction costs. Enter 0 for explicitly absent debt or costs.'));
        const comparison = data.finalScenario ? data.finalReturnComparison : data.analysis.returnComparison;
        if (comparison) {
          downsideReport.append(el('p',{},'Five-year comparison using the same sponsor equity, entry financing, exit multiple, exit debt and cash, and distributions. Revenue growth and EBITDA margin vary by case.'),
            table(['Five-year outcome','Seller plan','Downside'],[
              ['Exit revenue (€k)',comparison.seller.exitRevenue,comparison.downside.exitRevenue],
              ['Exit EBITDA (€k)',comparison.seller.exitEbitda,comparison.downside.exitEbitda],
              ['MOIC (×)',comparison.seller.moic,comparison.downside.moic],
              ['IRR (%)',comparison.seller.irr,comparison.downside.irr]]));
        }
        if (scenario.notices?.length) downsideReport.append(el('p',{class:'range-notice'},scenario.notices.join(' ')));
        if (data.after?.downsideException) downsideReport.append(el('p',{},'Documented exception · '+data.after.downsideException));
      }
      body.append(content);
    }
    if (key === 'downside' && !isComplete) {
      const controls = el('div',{class:'grid'},Object.entries(config.scenarioFields).map(([field,title])=>
        el('label',{},title,number('scenario-'+field,prior?.scenario[field] ?? data.defaults[field],title))));
      const inputs = detail('Edit downside assumptions',controls);
      if (!isBefore) {
        inputs.open = true;
        controls.after(el('label',{class:'reason'},'Document a downside exception if inputs are unavailable',
          el('textarea',{name:'downside-exception',maxlength:500,rows:2},data.pending?.downsideException ?? '')));
      }
      body.append(inputs);
    }
    const [heading, inputRow] = body.children;
    const [sellerCell, ...answerCells] = inputRow.children;
    const detailContent = body.querySelector('.check-findings');
    const reason = body.querySelector(':scope > .range-notice');
    const scenarioPanel = body.querySelector(':scope > details:not(.assessment-note)');
    const afterCell = answerCells.at(-1);
    const note = body.querySelector(':scope > .assessment-note');
    if (note) afterCell.append(note);
    if (reason) afterCell.append(reason);
    if (key === 'asking_price' && !isBefore) {
      const denominator = data.analysis.adjustments.buyer.value;
      const multiples = el('p',{class:'muted'});
      const updateMultiple = () => {
        const bounds = isComplete ? [currentAnswer?.minimum,currentAnswer?.maximum] :
          ['min','max'].map(name=>afterCell.querySelector(`[name="asking_price-${name}"]`).valueAsNumber);
        const [low,high] = bounds;
        multiples.textContent = denominator > 0 && Number.isFinite(low) && Number.isFinite(high) && low>=0 && low<=high
          ? `Implied EV / buyer-normalised EBITDA: ${amount(low/denominator,'×')}–${amount(high/denominator,'×')} (EBITDA ${amount(denominator,'€k')}).`
          : 'Enter an EV range in €k to see the implied buyer-normalised EBITDA multiples.';
      };
      afterCell.append(multiples);
      afterCell.addEventListener('input',updateMultiple);
      updateMultiple();
    }
    if (legacyCostRange(previousAnswer)) answerCells[0].prepend(el('small',{class:'muted'},'Staff-only range from earlier version'));
    if (scenarioPanel) scenarioPanel.classList.add('scenario-panel');

    const rangePanel = el('div',{class:'assessment-range'});
    const actual = data.companyFinancials.filter(row=>row.period==='Actual').at(-1);
    const historyValues = {growth:data.historicalGrowth,margin:actual?.['EBITDA margin'],
      staff:[actual?.staff,actual?.materials,actual?.other].every(Number.isFinite)
        ? actual.staff+actual.materials+actual.other : null,
      productivity:actual?.revenue>0 && workbook.actual.at(-1).employees>0
        ? actual.revenue/workbook.actual.at(-1).employees : null,
      capex:actual?.revenue>0 && Number.isFinite(actual.capex) ? 100*actual.capex/actual.revenue : null,
      nwc:actual?.revenue>0 && Number.isFinite(actual.nwc) ? 100*actual.nwc/actual.revenue : null,
      cash_flow:workbook.actual.at(-1)?.fcff,adjusted_ebitda:workbook.seller?.reported};
    const compatible = {growth:'growth',margin:'margin',productivity:'productivity',capex:null,nwc:null};
    const peer = !isBefore ? primaryPeer(benchmarks,compatible[key]) ??
      (key==='productivity' ? benchmarks.find(row=>row.metric==='productivity') : null) : null;
    const historicalFinding = ['margin','productivity','capex','nwc'].includes(key) ?
      internal.find(item=>Number.isFinite(item.values?.low) && item.values.unit === unit) : null;
    const costHistory = key === 'staff' ? data.companyFinancials.filter(row=>row.period==='Actual' &&
      [row.staff,row.materials,row.other].every(Number.isFinite)).map(row=>row.staff+row.materials+row.other) : [];
    const reportedEbitdaHistory = key === 'adjusted_ebitda' ? workbook.actual.map(row=>row.ebitda).filter(Number.isFinite) : [];
    const valuationReferenceValues = key === 'asking_price' && !isBefore
      ? (internal[0]?.sources ?? []).map(item=>item.value*data.analysis.adjustments.buyer.value).filter(Number.isFinite) : [];
    const referenceBand = !isBefore && historicalFinding ? {label:'Historical range',
      values:[historicalFinding.values.low,historicalFinding.values.high]} :
      !isBefore && costHistory.length ? {label:'Historical combined cost range',values:[Math.min(...costHistory),Math.max(...costHistory)]} :
      !isBefore && reportedEbitdaHistory.length ? {label:'Historical reported EBITDA range',
        values:[Math.min(...reportedEbitdaHistory),Math.max(...reportedEbitdaHistory)]} :
      valuationReferenceValues.length ? {label:'Implied EV from documented multiples',
        values:[Math.min(...valuationReferenceValues),Math.max(...valuationReferenceValues)]} : null;
    const extraMarkers = isBefore ? [] : key === 'downside' ?
      [['BEFORE MOIC',data.analysis.projected.moic,14],['AFTER MOIC',data.finalScenario?.moic,34]] :
      key === 'cash_flow' ? [['Recalculated',internal[0]?.values?.rebuilt,54]] :
      key === 'adjusted_ebitda' ? [['Buyer normalised',data.analysis.adjustments.buyer.value,54]] : [];
    const currentBounds = () => {
      if (isComplete) return currentAnswer;
      const inputs = ['min','max'].map(name=>afterCell.querySelector(`[name="${key}-${name}"]`));
      return {minimum:inputs[0].value === '' ? null : inputs[0].valueAsNumber,
        maximum:inputs[1].value === '' ? null : inputs[1].valueAsNumber};
    };
    const updateAxis = () => {
      const current=currentBounds();
      const valid=validBounds(key,current?.minimum ?? null,current?.maximum ?? null);
      const old = !isBefore && !legacyCostRange(previousAnswer) ? previousAnswer : null;
      rangePanel.replaceChildren(assessmentAxis({key,unit,seller:value,history:historyValues[key],
        before:isBefore?current:old,after:isBefore?null:current,benchmark:peer,valid,referenceBand,extraMarkers,revealed:!isBefore}));
      if (isWideRange(key,current?.minimum,current?.maximum))
        rangePanel.append(el('p',{class:'range-width-note'},'Your selected range is relatively wide. Please confirm that it reflects your intended assessment.'));
    };
    if (!isComplete) afterCell.addEventListener('input',updateAxis);
    updateAxis();
    const cells = [heading,sellerCell];
    let evidencePanel;
    if (isBefore) cells.push(afterCell);
    else {
      const brief = assessmentFinding(key,data,primary,signalRow ? [signalRow,...benchmarks.filter(row=>row!==signalRow)] : benchmarks);
      evidencePanel = el('div',{class:'evidence-panel',id:`evidence-${key}`,hidden:''},detailContent);
      const toggle = el('button',{type:'button',class:'evidence-toggle secondary','aria-expanded':'false',
        'aria-controls':evidencePanel.id},'View check details');
      toggle.onclick = () => {
        evidencePanel.hidden = !evidencePanel.hidden;
        toggle.setAttribute('aria-expanded',String(!evidencePanel.hidden));
        toggle.textContent = evidencePanel.hidden ? 'View check details' : 'Hide check details';
      };
      const tool = el('div',{class:'tool-cell'},el('p',{},brief),
        
        primary?.status === 'Review' && (key === 'margin' || key === 'growth') ? el('small',{},primary.message) : null,
        el('small',{},'Ask the seller: '+data.analysis.questions[key]),toggle);
      cells.push(tool,el('div',{class:'assessment-answers'},answerCells[0],afterCell));
    }
    const headings = isBefore ? ['Financial assumption','Seller’s figure','Investor BEFORE'] :
      ['Financial assumption','Seller’s figure','Tool finding','Investor BEFORE / AFTER'];
    cells.forEach((cell,index)=>{cell.dataset.column = headings[index];});
    const contexts = contextCharts.length ? detail('Supporting comparison charts',el('div',{class:'findings-grid'},
      contextCharts.map(row=>benchmarkCard(data,key,row)))) : null;
    if (contexts) contexts.className='assessment-range supporting-charts';
    if (!isBefore && key === 'downside' && scenario) downsideReport.prepend(
      el('h4',{},'IRR and required return (%)'),
      assessmentAxis({key:'Downside IRR',unit:'%',seller:null,history:null,
        extraMarkers:[['BEFORE IRR',data.analysis.projected.irr,14],['AFTER IRR',data.finalScenario?.irr,34],
          ['Required return',scenario.values.target,54]],valid:true,revealed:true}),
      el('p',{class:'muted'},'Meeting the return target and the plausibility of scenario assumptions are separate assessments.'));
    body.replaceChildren(...cells,rangePanel,...(contexts ? [contexts] : []),...(key === 'downside' && !isBefore ? [downsideReport] : []),...(scenarioPanel ? [scenarioPanel] : []),...(evidencePanel ? [evidencePanel] : []));
    body.classList.add(isBefore ? 'compact-before' : 'compact-after');
    return body;
  });
  const assessment = el('section',{id:'assessment',class:'assessment'},
    el('div',{class:'stage-heading'},el('p',{class:'stage-label'},isBefore ? 'Stage 1 of 2' : 'Stage 2 of 2'),
      el('h2',{},isComplete ? 'Completed assessment' : isBefore ? 'Independent assessment' : 'Review tool findings'),
      el('p',{class:'case-title'},workbook.profile.Company ?? 'Company financials'),
      el('p',{class:'muted'},isBefore ?
        'Enter an optional range and rate concern from 1 to 5. Choose N/A when you cannot assess an assumption.' :
        isComplete ? 'Both submissions are saved.' :
        'Your BEFORE answers are locked. Review the evidence and keep or revise your answers.')));
  const titles = isBefore ? ['Financial assumption','Seller’s figure','Investor BEFORE'] :
    ['Financial assumption','Seller’s figure','Tool finding','Investor BEFORE / AFTER'];
  form.append(el('div',{class:'checks compact-checks'},
    el('div',{class:`assessment-columns ${isBefore ? 'compact-before' : 'compact-after'}`,'aria-hidden':'true'},
      titles.map(title=>el('strong',{},title))),cards));
  if (data.analysis) {
    const {analysis} = data;
    form.append(detail('Trade working capital by year',table(['Year','Balance (€k)','Annual change (€k)'],
      analysis.nwc.map(row=>[String(row.year),row.balance,row.change]))));

  }
  if (stage === 'after') {
    form.append(el('div',{class:'feedback'},el('h3',{},'Feedback'),
      el('p',{class:'muted'},'Rate each statement from 1 (strongly disagree) to 5 (strongly agree).'),
      config.feedbackLabels.map((label,index)=>{
        const field = score('feedback-'+index,data.pending?.feedback?.[index] ?? null,label);
        field.required = true;
        field.options[0].text = 'Select';
        return el('label',{},el('span',{},label),field);
      })));
  }
  if (stage !== 'complete') {
    const submit = el('button',{},stage === 'before' ? 'Submit BEFORE' : 'Submit AFTER');
    form.append(submit);
    form.onsubmit = async event => {
      event.preventDefault(); submit.disabled = true;
      const inputs = new FormData(form);
      const numeric = name => inputs.get(name) === '' || !inputs.has(name) ? null : Number(inputs.get(name));
      const answers = Object.fromEntries(config.labels.map(([key])=>[key,{minimum:numeric(key+'-min'),maximum:numeric(key+'-max'),concern:inputs.get(key+'-score')==='na'?null:numeric(key+'-score'),reason:inputs.get(key+'-reason')}]));
      const scenario = Object.fromEntries(Object.keys(config.scenarioFields).map(key=>[key,numeric('scenario-'+key)]));
      try {
        render(await request(`/api/review/${data.token}/${stage}`,{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({answers,scenario,downsideException:inputs.get('downside-exception'),feedback:config.feedbackLabels.map((_,i)=>numeric('feedback-'+i))})}));
        document.querySelector('#assessment').scrollIntoView();
        status.textContent = 'Assessment saved.';
      } catch(error) {
        status.textContent = error.message;
        const card = error.field && document.getElementById('check-'+error.field);
        if (card) {
          let alert = card.querySelector('.card-error');
          if (!alert) { alert = el('p',{class:'card-error',role:'alert'}); card.prepend(alert); }
          alert.textContent = error.message;
          if (error.field === 'downside') card.querySelector('.scenario-panel')?.setAttribute('open','');
          card.scrollIntoView();
        } else status.scrollIntoView();
      }
      finally {submit.disabled = false;}
    };
  }
  if (data.pending) assessment.prepend(el('p',{class:'card-error'},'Your previous submission is saved locally and awaits Google Sheets confirmation. Submit again to retry the saved answers.'));
  assessment.append(form);
  if (!isBefore && data.analysis.combinedInterpretation) {
    const {connections,sellerEvidence} = data.analysis.combinedInterpretation;
    assessment.insertBefore(detail('How the financial assumptions fit together',el('div',{},
      connections.map(text=>el('p',{},text)),
      sellerEvidence.length ? el('div',{},el('strong',{},'Evidence cited by the seller, for verification'),
        el('ul',{},sellerEvidence.map(text=>el('li',{},text)))) : null)),form);
  }
  if (!isBefore) assessment.append(detail('Ten-check evidence summary',
    table(['Check','Finding','Evidence','Why it matters'],summaryRows)));
  const annual = detail('Workbook checks and annual calculations',companyReview(data));
  annual.className = 'annual-panel';
  review.replaceChildren(workbookPanel,annual,assessment);
}

let participantId = localStorage.getItem('investment-participant-id');
if (!participantId) {
  participantId = Array.from(crypto.getRandomValues(new Uint8Array(32)), byte=>byte.toString(16).padStart(2,'0')).join('');
  localStorage.setItem('investment-participant-id', participantId);
}
const uploadForm = document.querySelector('#upload');
const workbookInput = document.querySelector('#workbook');
let uploading = false;
async function uploadWorkbook() {
  const file = workbookInput.files[0];
  if (!file || uploading) return;
  const button = uploadForm.querySelector('button');
  uploading = true;
  button.disabled = true;
  status.textContent = 'Reading workbook…';
  try {
    render(await request('/api/workbook',{method:'POST',
      headers:{'Content-Type':'application/octet-stream','X-Participant-Id':participantId},body:file}));
    status.textContent = 'Workbook ready.';
  } catch(error) {
    status.textContent = error.message || 'The workbook could not be opened. Try again.';
  } finally {
    uploading = false;
    button.disabled = false;
  }
}
uploadForm.onsubmit = event => {
  event.preventDefault();
  uploadWorkbook();
};
workbookInput.addEventListener('change',uploadWorkbook);
const previous = localStorage.getItem('investment-review');
if (previous) request(`/api/review/${previous}`).then(render).catch(()=>localStorage.removeItem('investment-review'));
