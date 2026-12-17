import {GoogleAuth} from 'google-auth-library';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {financials, labels} from './analysis.js';
import {comparisons} from './orbis.js';

export const TABS = {
  Participants:['event_id','participant_id','created_at'],
  Sessions:['event_id','participant_id','session_id','case_name','evaluation_order','stage','submitted_at','status','application_version','benchmark_version'],
  Assessments:['event_id','participant_id','session_id','case_name','stage','check_key','check_name','minimum','maximum','concern','explanation','concern_change','midpoint_change','width_change','basis'],
  Downside:['event_id','participant_id','session_id','stage','assumptions_json','moic','irr_percent','target_gap_pp','exception'],
  Feedback:['event_id','participant_id','session_id','stage','question_1','question_2','question_3','question_4'],
  'Benchmark Snapshots':['event_id','participant_id','session_id','stage','findings_json','benchmarks_json','benchmark_version']
};
const digest = value => createHash('sha256').update(value).digest('hex');
const appVersion = JSON.parse(readFileSync(new URL('./package.json',import.meta.url))).version;
const benchmarkVersion = digest(Buffer.concat(['./config/orbis_benchmarks.json.gz','./config/orbis_peer_references.json',
  './config/cpi.json','./orbis.js'].map(path=>readFileSync(new URL(path,import.meta.url)))));
const midpoint = r => Number.isFinite(r?.minimum) && Number.isFinite(r?.maximum) ? (r.minimum+r.maximum)/2 : null;
const width = r => Number.isFinite(r?.minimum) && Number.isFinite(r?.maximum) ? r.maximum-r.minimum : null;
const difference = (after,before) => Number.isFinite(after) && Number.isFinite(before) ? after-before : '';

export function makeEvent(record, stage, submission, participant, order) {
  const workbook = JSON.parse(record.workbook);
  const previous = record.before ? JSON.parse(record.before) : null;
  const caseName = String(workbook.profile.Company ?? 'Unnamed case');
  const session = digest(record.token).slice(0,32);
  const identity = digest(`${session}:${stage}`);
  const result = financials(workbook,submission.scenario);
  const findings = financials(workbook, stage === 'after' ? previous?.scenario : submission.scenario);
  const peers = previous?.peerSnapshot ?? submission.peerSnapshot ?? comparisons(workbook,findings.values);
  const rows = {};
  const add = (tab, suffix, values) => {
    (rows[tab] ??= []).push([`${identity}:${suffix}`,...values].map(v=>v == null ? '' : v));
  };
  add('Participants','participant',[participant,submission.submitted]);
  add('Sessions','session',[participant,session,caseName,order,stage,submission.submitted,
    stage==='after'?'Complete':'Before submitted',appVersion,benchmarkVersion]);
  for (const [key,name] of labels) {
    const current = submission.answers[key] ?? {};
    const before = previous?.answers?.[key];
    const compatible = key !== 'staff' || current.basis === before?.basis;
    add('Assessments',key,[participant,session,caseName,stage,key,name,current.minimum,current.maximum,current.concern === null ? 'N/A' : current.concern,
      current.reason,stage==='after'&&compatible?difference(current.concern,before?.concern):'',
      stage==='after'&&compatible?difference(midpoint(current),midpoint(before)):'',
      stage==='after'&&compatible?difference(width(current),width(before)):'',current.basis]);
  }
  add('Downside','downside',[participant,session,stage,JSON.stringify(result.projected.values),result.projected.moic,
    result.projected.irr,result.projected.targetGap,submission.downsideException]);
  if (stage==='after') {
    add('Feedback','feedback',[participant,session,stage,...submission.feedback]);
  }
  add('Benchmark Snapshots','snapshots',[participant,session,stage,
    JSON.stringify({values:findings.values,internal:findings.internal,questions:findings.questions,
      combinedInterpretation:findings.combinedInterpretation, returnComparison:result.returnComparison,
      entryBridge:result.projected.entryBridge,
      newConcerns:stage==='after' ? labels.filter(([key])=>{
        const from=previous?.answers?.[key]?.concern, to=submission.answers[key]?.concern;
        return Number.isInteger(from) && from <= 2 && Number.isInteger(to) && to >= 3;
      }).map(([key])=>key) : [],
      thresholdEvaluation:peers.rows.filter(row=>row.primaryThresholdEligible).map(row=>{
        const check = {real_growth:'growth',margin_change:'margin',materials:'staff',staff:'staff'}[row.metric] ?? row.metric;
        const initial = (previous?.answers ?? submission.answers)[check];
        const concern = initial?.concern ?? null;
        const compare = warning => concern === null ? 'N/A' : concern >= 3
          ? warning ? 'Match: concern' : 'Missed concern' : warning ? 'Possible false alarm' : 'Match: no concern';
        const range = check === row.metric && row.metric !== 'staff' ? [initial?.minimum ?? null,initial?.maximum ?? null] : null;
        const lower = ['staff','materials','other_costs','nwc'].includes(row.metric);
        const boundary = range?.[lower ? 0 : 1];
        const crosses = cut => Number.isFinite(boundary) ? lower ? boundary < row.percentiles[cut] : boundary > row.percentiles[cut] : null;
        return {check,metric:row.metric,concern,range,amberOrRed:compare(['Amber','Red'].includes(row.primaryWarning)),
          redOnly:compare(row.primaryWarning==='Red'), rangeCrossesAmber:crosses(lower?25:75), rangeCrossesRed:crosses(lower?10:90)};
      })}),
    JSON.stringify(peers),benchmarkVersion]);
  return {identity, rows};
}

export class SheetsStore {
  constructor({spreadsheetId, credentials, keyFile, transport} = {}) {
    this.spreadsheetId = spreadsheetId;
    this.auth = transport ? null : new GoogleAuth({
      ...(credentials ? {credentials} : {}), ...(keyFile ? {keyFile} : {}),
      scopes:['https://www.googleapis.com/auth/spreadsheets']
    });
    this.transport = transport;
  }
  async request(method, endpoint, body) {
    if (this.transport) return this.transport(method,endpoint,body);
    const client = await this.auth.getClient();
    const response = await client.request({url:`https://sheets.googleapis.com/v4/spreadsheets/${this.spreadsheetId}${endpoint}`,
      method, data:body, timeout:20000, retry:false});
    return response.data;
  }
  async initialise() {
    let metadata = await this.request('GET','?fields=sheets(properties(title))');
    let existing = new Set((metadata.sheets ?? []).map(sheet=>sheet.properties.title));
    for (const name of Object.keys(TABS)) {
      if (!existing.has(name)) {
        try { await this.request('POST',':batchUpdate',{requests:[{addSheet:{properties:{title:name}}}]}); }
        catch (error) {
          metadata = await this.request('GET','?fields=sheets(properties(title))');
          existing = new Set((metadata.sheets ?? []).map(sheet=>sheet.properties.title));
          if (!existing.has(name)) throw error;
        }
      }
      const range = encodeURIComponent(`'${name.replaceAll("'","''")}'!1:1`);
      const result = await this.request('GET',`/values/${range}`);
      const header = result.values?.[0] ?? [];
      if (header.length && JSON.stringify(header)!==JSON.stringify(TABS[name]))
        throw new Error(`The ${name} tab has different headers. Existing data were preserved.`);
      if (!header.length) await this.request('PUT',`/values/${encodeURIComponent(`'${name}'!A1`)}?valueInputOption=RAW`,
        {values:[TABS[name]]});
    }
  }
  async send(event) {
    await this.initialise();
    for (const [tab, rows] of Object.entries(event.rows)) {
      const col = encodeURIComponent(`'${tab}'!A:A`);
      const existing = new Set((await this.request('GET',`/values/${col}`)).values?.flat() ?? []);
      const missing = rows.filter(row=>!existing.has(row[0]));
      if (missing.length) await this.request('POST',`/values/${encodeURIComponent(`'${tab}'!A:A`)}:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS`,
        {majorDimension:'ROWS',values:missing});
    }
  }
}
