import express from 'express';
import {createHash, randomBytes, timingSafeEqual} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {mkdirSync} from 'node:fs';
import {dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {readWorkbook, finite} from './workbook.js';
import {financials, labels, assessmentMetrics, feedbackLabels, scenarioFields, scenario as calculateScenario} from './analysis.js';
import {comparisons, databaseStatus, growthPriceContext} from './orbis.js';
import {SheetsStore, makeEvent} from './research_sheets.js';
import {validBounds, downsideExceptionRequired} from './public/assessment.js';

const app = express();
app.disable('x-powered-by');
const production = process.env.NODE_ENV === 'production';
const password = process.env.IC_ACCESS_PASSWORD;
const peerAccess = process.env.IC_ORBIS_ALLOW_COMPANY_RECORDS;
const namedPeers = peerAccess === 'true' || (Boolean(password) && peerAccess !== 'false');
const submissions = process.env.IC_SUBMISSIONS_DB || 'runtime/submissions.sqlite3';
if (production && (!password || !process.env.IC_SUBMISSIONS_DB))
  throw new Error('Production requires IC_ACCESS_PASSWORD and a persistent IC_SUBMISSIONS_DB path.');
mkdirSync(dirname(submissions), {recursive: true, mode: 0o700});
const db = new DatabaseSync(submissions);
db.exec(`PRAGMA journal_mode=WAL;
  CREATE TABLE IF NOT EXISTS reviews (
    token TEXT PRIMARY KEY, digest TEXT NOT NULL, workbook TEXT NOT NULL, before TEXT, after TEXT
  );
  CREATE TABLE IF NOT EXISTS research_outbox (
    token TEXT NOT NULL, stage TEXT NOT NULL, submission TEXT NOT NULL, event TEXT NOT NULL,
    synced INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(token,stage)
  );
  CREATE TABLE IF NOT EXISTS research_sessions (
    token TEXT PRIMARY KEY, participant TEXT NOT NULL, evaluation_order INTEGER NOT NULL
  );`);
const credentialsJSON = process.env.IC_GOOGLE_SERVICE_ACCOUNT_JSON;
const keyFile = process.env.IC_GOOGLE_CREDENTIALS_FILE;
const sheetsEnabled = Boolean(credentialsJSON || keyFile);
const sheets = sheetsEnabled ? new SheetsStore({
  spreadsheetId:process.env.IC_GOOGLE_SPREADSHEET_ID || '1wh4t0umOrDWIqKNVZilT-LM09DOkyoorCTkFLMPRXwY',
  ...(credentialsJSON ? {credentials:JSON.parse(credentialsJSON)} : {keyFile})
}) : null;
let sendQueue = Promise.resolve();
function synchronise(event) {
  const operation = sendQueue.then(()=>sheets.send(event));
  sendQueue = operation.catch(()=>{});
  return operation;
}
const publicPath = fileURLToPath(new URL('./public', import.meta.url));
const hash = value => createHash('sha256').update(value).digest();

app.use((req, res, next) => {
  res.set({'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'self'; base-uri 'none'; frame-ancestors 'none'"});
  if (!password) return next();
  const header = req.get('authorization') ?? '';
  const credential = header.startsWith('Basic ') ? Buffer.from(header.slice(6), 'base64').toString() : '';
  const sep = credential.indexOf(':');
  if (sep >= 0 && timingSafeEqual(hash(credential.slice(sep + 1)), hash(password))) return next();
  res.set('WWW-Authenticate', 'Basic realm="Investment Challenger", charset="UTF-8"').status(401).send('Sign in to continue.');
});
app.use('/api', (req, res, next) => { res.set('Cache-Control', 'no-store'); next(); });
app.use('/api', express.json({limit: '128kb'}));
app.get('/api/health', (req, res) => res.json(databaseStatus()));
app.get('/api/config', (req, res) => res.json({labels, assessmentMetrics, feedbackLabels, scenarioFields, namedPeers}));

function response(record) {
  const workbook = JSON.parse(record.workbook);
  const before = record.before && JSON.parse(record.before);
  const after = record.after && JSON.parse(record.after);
  const analysis = financials(workbook, before?.scenario);
  const finalAnalysis = after ? financials(workbook, after.scenario) : null;
  const stage = after ? 'complete' : before ? 'after' : 'before';
  const pending = db.prepare('SELECT submission FROM research_outbox WHERE token=? AND stage=? AND synced=0').get(record.token,stage);
  const pendingAnswers = pending ? JSON.parse(pending.submission) : null;
  if (pendingAnswers) delete pendingAnswers.peerSnapshot;
  return {pending:pendingAnswers, token: record.token, stage, workbook, before, after, values: analysis.values,
    defaults: analysis.projected.values, companyFinancials: analysis.companyFinancials, historicalGrowth:analysis.historicalGrowth, ...(before ? {analysis, growthPriceContext:growthPriceContext(workbook,analysis.historicalGrowth), finalScenario: finalAnalysis?.projected ?? null, finalReturnComparison:finalAnalysis?.returnComparison ?? null, benchmarks: before.peerSnapshot ?? comparisons(workbook, analysis.values)} : {})};
}

app.post('/api/workbook', express.raw({type: 'application/octet-stream', limit: '8mb'}), async (req, res) => {
  if (!Buffer.isBuffer(req.body)) return res.status(400).json({error: 'Select an Excel workbook.'});
  let workbook;
  try { workbook = await readWorkbook(req.body); }
  catch (error) { return res.status(400).json({error: error.message}); }
  const token = randomBytes(32).toString('hex');
  const digest = hash(req.body).toString('hex');
  const participant = /^[0-9a-f]{64}$/.test(req.get('x-participant-id') ?? '') ?
    hash(req.get('x-participant-id')).toString('hex').slice(0,32) : randomBytes(16).toString('hex');
  const order = db.prepare('SELECT count(*) AS total FROM research_sessions WHERE participant=?').get(participant).total + 1;
  const record = {token, digest, workbook: JSON.stringify(workbook)};
  db.prepare('INSERT INTO reviews (token,digest,workbook) VALUES (?,?,?)').run(token, digest, record.workbook);
  db.prepare('INSERT INTO research_sessions (token,participant,evaluation_order) VALUES (?,?,?)').run(token,participant,order);
  res.json(response(record));
});

app.param('token', (req, res, next, token) => {
  if (/^[0-9a-f]{64}$/.test(token)) req.record = db.prepare('SELECT * FROM reviews WHERE token=?').get(token);
  if (!req.record) return res.status(404).json({error: 'Assessment not found.'});
  next();
});
app.get('/api/review/:token', (req, res) => res.json(response(req.record)));
app.get('/api/review/:token/peers/:metric', (req, res) => {
  const {record, params} = req;
  if (!record.before || !namedPeers) return res.sendStatus(403);
  const workbook = JSON.parse(record.workbook);
  const {values} = financials(workbook, JSON.parse(record.before).scenario);
  res.json(comparisons(workbook, values, params.metric).rows.filter(row => row.metric === params.metric));
});
app.post('/api/review/:token/:stage', async (req, res) => {
  const {stage} = req.params;
  const {record} = req;
  if (!['before', 'after'].includes(stage)) return res.sendStatus(404);
  if ((stage === 'after' && !record.before) || record[stage]) return res.status(409).json({error: 'This assessment stage cannot be changed.'});
  const pendingSubmission = db.prepare('SELECT * FROM research_outbox WHERE token=? AND stage=?').get(record.token,stage);
  const payload = pendingSubmission ? JSON.parse(pendingSubmission.submission) : (req.body ?? {});
  const workbook = JSON.parse(record.workbook);
  const answers = {};
  for (const [key, name] of labels) {
    if (!Object.hasOwn(payload.answers?.[key] ?? {},'concern'))
      return res.status(400).json({error:`Select a concern rating or N/A for ${name}.`,field:key});
    const {minimum = null, maximum = null, concern = null, reason = ''} = payload.answers?.[key] ?? {};
    if (!validBounds(key,minimum,maximum))
      return res.status(400).json({error: `Enter a valid minimum and maximum for ${name} in the units shown.`, field:key});
    if (concern !== null && (!Number.isInteger(concern) || concern < 1 || concern > 5))
      return res.status(400).json({error: `Invalid concern score for ${name}.`});
    const explanation = typeof reason === 'string' ? reason.trim().slice(0,500) : '';
    answers[key] = {minimum, maximum, concern, ...(key==='staff'?{basis:'combined operating costs'}:{}), ...(explanation ? {reason:explanation} : {})};
  }
  const scenario = Object.fromEntries(Object.keys(scenarioFields).filter(key => finite(payload.scenario?.[key]))
    .map(key => [key, payload.scenario[key]]));
  const saved = {answers, scenario, submitted: pendingSubmission?.submission ? JSON.parse(pendingSubmission.submission).submitted : new Date().toISOString()};
  if (stage === 'before' && !pendingSubmission) saved.peerSnapshot = comparisons(workbook,financials(workbook,scenario).values);
  if (stage === 'after') {
    const result = calculateScenario(workbook, scenario);
    if (downsideExceptionRequired(result)) {
      const exception = typeof payload.downsideException === 'string' ? payload.downsideException.trim().slice(0,500) : '';
      if (!exception) return res.status(400).json({field:'downside',error:
        `Complete the downside inputs and return target or document why they are unavailable. ${result.gap ?? ''}`.trim()});
      saved.downsideException = exception;
    }
    if (!Array.isArray(payload.feedback) || payload.feedback.length !== feedbackLabels.length ||
        payload.feedback.some(value => !Number.isInteger(value) || value < 1 || value > 5))
      return res.status(400).json({error: 'Complete all four feedback ratings.'});
    saved.feedback = payload.feedback;
  }
  if (!sheets && !production) {
    const update = db.prepare(`UPDATE reviews SET ${stage}=? WHERE token=? AND ${stage} IS NULL`);
    if (!update.run(JSON.stringify(saved), record.token).changes) return res.sendStatus(409);
    return res.json(response({...record, [stage]: JSON.stringify(saved)}));
  }
  let pending = db.prepare('SELECT * FROM research_outbox WHERE token=? AND stage=?').get(record.token,stage);
  if (!pending) {
    const session = db.prepare('SELECT * FROM research_sessions WHERE token=?').get(record.token) ??
      {participant:hash(record.token).toString('hex').slice(0,32),evaluation_order:1};
    const event = makeEvent(record,stage,saved,session.participant,session.evaluation_order);
    db.prepare('INSERT OR IGNORE INTO research_outbox (token,stage,submission,event) VALUES (?,?,?,?)')
      .run(record.token,stage,JSON.stringify(saved),JSON.stringify(event));
    pending = db.prepare('SELECT * FROM research_outbox WHERE token=? AND stage=?').get(record.token,stage);
  }
  try {
    if (!sheets) throw new Error('Google Sheets credentials are not configured.');
    await synchronise(JSON.parse(pending.event));
    db.exec('BEGIN IMMEDIATE');
    try {
      db.prepare(`UPDATE reviews SET ${stage}=? WHERE token=? AND ${stage} IS NULL`).run(pending.submission,record.token);
      db.prepare('UPDATE research_outbox SET synced=1 WHERE token=? AND stage=?').run(record.token,stage);
      db.exec('COMMIT');
    } catch (error) { db.exec('ROLLBACK'); throw error; }
    return res.json(response(db.prepare('SELECT * FROM reviews WHERE token=?').get(record.token)));
  } catch (error) {
    console.error('Research storage failed:',error.message);
    return res.status(503).json({error:'Research storage is temporarily unavailable. Your submission is saved locally. Retry to confirm it in Google Sheets.',pending:true});
  }
});
app.use(express.static(publicPath));
app.use((error, req, res, next) => {
  if (res.headersSent) return next(error);
  if (!error.status || error.status >= 500) console.error(error);
  res.status(error.status || 500).json({error: error.status === 413 ? 'File is too large.' : 'The request could not be completed.'});
});
const port = process.env.PORT || 3000;
const server = app.listen(Number(port), () => console.log(`Investment Challenger listening on port ${server.address().port}`));
