import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {once} from 'node:events';
import {fileURLToPath} from 'node:url';

const chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const pause = ms => new Promise(resolve=>setTimeout(resolve,ms));
test('browser renders workbook and both assessment stages', {skip:!existsSync(chrome),timeout:30000}, async () => {
  const dir=await mkdtemp(join(tmpdir(),'ic-browser-'));
  const server=spawn(process.execPath,['server.js'],{env:{...process.env,PORT:'0',NODE_ENV:'test',IC_ACCESS_PASSWORD:'',IC_SUBMISSIONS_DB:join(dir,'db.sqlite3'),IC_GOOGLE_CREDENTIALS_FILE:'',IC_GOOGLE_SERVICE_ACCOUNT_JSON:''}});
  let browser, socket;
  try {
    const [message]=await once(server.stdout,'data');
    const port=message.toString().match(/port (\d+)/)?.[1];
    assert.ok(port);
    browser=spawn(chrome,['--headless','--disable-gpu','--no-sandbox','--remote-debugging-port=0',`--user-data-dir=${dir}/chrome`,`http://localhost:${port}`],{stdio:'ignore'});
    let debugPort;
    for (let i=0;i<100 && !debugPort;i++) {
      try {debugPort=(await readFile(join(dir,'chrome','DevToolsActivePort'),'utf8')).split('\n')[0];} catch {await pause(100);}
    }
    assert.ok(debugPort,'Chrome debugging port unavailable');
    const pages=await (await fetch(`http://localhost:${debugPort}/json`)).json();
    socket=new WebSocket(pages.find(page=>page.type==='page').webSocketDebuggerUrl);
    await once(socket,'open');
    let id=0; const pending=new Map();
    socket.addEventListener('message',event=>{const msg=JSON.parse(event.data); if (pending.has(msg.id)) {
      const {resolve,reject}=pending.get(msg.id); pending.delete(msg.id);
      msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
    }});
    const send=(method,params={})=>new Promise((resolve,reject)=>{const n=++id; pending.set(n,{resolve,reject}); socket.send(JSON.stringify({id:n,method,params}));});
    const evaluate=async expression=>{const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
      if (result.exceptionDetails) throw new Error(result.exceptionDetails.text); return result.result.value;};
    for (let i=0;i<100 && !await evaluate('typeof document.querySelector("#upload")?.onsubmit === "function"');i++) await pause(100);
    const {result:{objectId}}=await send('Runtime.evaluate',{expression:'document.querySelector("#workbook")'});
    assert.ok(objectId);
    await send('DOM.setFileInputFiles',{objectId,files:[fileURLToPath(new URL('../examples/fictional-case-a.xlsx',import.meta.url))]});
    const waitFor=async text=>{for(let i=0;i<100;i++){const status=await evaluate('document.querySelector("#status").textContent');
      if(status===text) return; if (status.includes('Cannot read')) throw new Error(status); await pause(100);} throw new Error(`Waiting for ${text}`);};
    await waitFor('Workbook ready.');
    assert.equal(await evaluate('document.querySelectorAll(".check-card").length'),10);
    assert.equal(await evaluate('document.querySelectorAll(".supporting-charts").length'),0);
    await evaluate(`document.querySelectorAll('select[name$="-score"]').forEach(s=>s.value='na'); document.querySelector('#assessment form').requestSubmit()`);
    await waitFor('Assessment saved.');
    assert.match(await evaluate('document.querySelector(".stage-heading h2").textContent'),/Review tool findings/);
    await evaluate(`document.querySelectorAll('select[name$="-score"]').forEach(s=>s.value='na'); document.querySelectorAll('select[name^="feedback-"]').forEach(s=>s.value='5'); document.querySelector('[name="downside-exception"]').value='Inputs unavailable'; document.querySelector('#assessment form').requestSubmit()`);
    for (let i=0;i<100 && !await evaluate('document.querySelector(".stage-heading h2").textContent.includes("Completed")');i++) await pause(100);
    assert.match(await evaluate('document.querySelector(".stage-heading h2").textContent'),/Completed/);
  } finally {socket?.close(); browser?.kill(); server.kill(); await rm(dir,{recursive:true,force:true,maxRetries:5,retryDelay:100});}
});
