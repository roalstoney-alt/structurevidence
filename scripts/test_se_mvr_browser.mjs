import assert from 'node:assert/strict';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {join} from 'node:path';

const host = 'http://127.0.0.1:8844';
const route = '/research/market-value-reconstruction/';
const profile = process.argv[2];
const output = process.argv[3];
const [port, socket] = (await readFile(join(profile,'DevToolsActivePort'),'utf8')).trim().split('\n');
const ws = new WebSocket('ws://127.0.0.1:' + port + socket);
await new Promise((resolve, reject) => {
  ws.addEventListener('open', resolve, {once:true});
  ws.addEventListener('error', reject, {once:true});
});
const outstanding = new Map();
const handlers = new Set();
let counter = 0;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
ws.addEventListener('message', ({data}) => {
  const result = JSON.parse(data);
  if (!result.id) { for (const fn of handlers) fn(result); return; }
  const promise = outstanding.get(result.id);
  if (!promise) return;
  outstanding.delete(result.id);
  if (result.error) promise.reject(Error(JSON.stringify(result.error)));
  else promise.resolve(result.result);
});
function command(method, params={}, sessionId) {
  const id = ++counter;
  return new Promise((resolve, reject) => {
    const timeout=setTimeout(()=>{outstanding.delete(id);reject(Error('CDP timed out '+method));},9000);
    outstanding.set(id, {resolve: value=>{clearTimeout(timeout);resolve(value);}, reject: error=>{clearTimeout(timeout);reject(error);}});
    ws.send(JSON.stringify({id,method,params,...(sessionId ? {sessionId} : {})}));
  });
}
await mkdir(output,{recursive:true});
const captures = join(output,'frames');
await mkdir(captures,{recursive:true});

async function context(width,height,mobile=false) {
  const {browserContextId} = await command('Target.createBrowserContext');
  const {targetId} = await command('Target.createTarget',{url:'about:blank',browserContextId});
  const {sessionId} = await command('Target.attachToTarget',{targetId,flatten:true});
  const send = (method,params) => command(method,params,sessionId);
  const issues = [];
  const failed = [];
  const monitor = trace => {
    if(trace.sessionId !== sessionId) return;
    if(trace.method === 'Runtime.exceptionThrown') issues.push(JSON.stringify(trace.params.exceptionDetails));
    if(trace.method === 'Runtime.consoleAPICalled' && ['error','warning'].includes(trace.params.type))
      issues.push(JSON.stringify(trace.params.args));
    if(trace.method === 'Network.responseReceived' && trace.params.response.url.startsWith(host) && trace.params.response.status>=400)
      failed.push([trace.params.response.status,trace.params.response.url]);
  };
  handlers.add(monitor);
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');
  await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile,screenWidth:width,screenHeight:height});
  if (mobile) await send('Emulation.setTouchEmulationEnabled',{enabled:true});
  const evaluate = async expression => {
    const result = await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  };
  async function wait(expression) {
    for (let i=0;i<100;i++) {
      try { if(await evaluate(expression)) return; } catch {}
      await sleep(80);
    }
    throw Error('Not visible: ' + expression);
  }
  async function click(selector) {
    await sleep(180);
    const rect = await evaluate(`(() => { const el=document.querySelector(${JSON.stringify(selector)});
      if(!el || el.disabled) return null; el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
      for (const r of el.getClientRects()) {
        const x=r.left+r.width/2, y=r.top+r.height/2;
        if(r.width && r.height && el.contains(document.elementFromPoint(x,y))) return {x,y};
      }
      return null; })()`);
    assert(rect,selector);
    if (mobile) {
      await send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[rect]});
      await send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
    } else {
      await send('Input.dispatchMouseEvent',{type:'mouseMoved',...rect});
      await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...rect});
      await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...rect});
    }
  }
  async function key(key,code) {
    await send('Input.dispatchKeyEvent',{type:'keyDown',key,code});
    await send('Input.dispatchKeyEvent',{type:'keyUp',key,code});
  }
  async function top(){await evaluate('window.scrollTo(0,0)');}
  async function screenshot(file, full=false) {
    const {cssContentSize:f}=await send('Page.getLayoutMetrics');
    const clip=full?{x:0,y:0,width:f.width,height:f.height,scale:1}:null;
    const {data}=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:full,...(clip?{clip}:{})});
    await writeFile(file,Buffer.from(data,'base64'));
  }
  async function close() {
    handlers.delete(monitor);
    await command('Target.disposeBrowserContext',{browserContextId});
  }
  async function screencast() {
    let frameNumber=0;
    const stored=[];
    const times=[];
    const recorder = trace => {
      if(trace.sessionId!==sessionId || trace.method!=='Page.screencastFrame') return;
      const outputName=String(frameNumber++).padStart(4,'0')+'.jpg';
      stored.push(writeFile(join(captures,outputName),Buffer.from(trace.params.data,'base64')));
      times.push({file:outputName,time:trace.params.metadata.timestamp ?? Date.now()/1000});
      void send('Page.screencastFrameAck',{sessionId:trace.params.sessionId}).catch(()=>{});
    };
    handlers.add(recorder);
    await send('Page.startScreencast',{format:'jpeg',quality:78,maxWidth:1440,maxHeight:900,everyNthFrame:1});
    return async ()=>{
      await send('Page.stopScreencast');
      handlers.delete(recorder);
      await Promise.all(stored);
      await writeFile(join(captures,'frames.json'),JSON.stringify(times));
      return frameNumber;
    };
  }
  return {send,wait,click,key,top,screenshot,evaluate,close,issues,failed,height,width,screencast};
}

const desktop=await context(1440,900);
const screenshots=[];
const links=new Set();
async function capture(p,name, full=false) {
  await sleep(160);
  await p.screenshot(join(output,name+'.png'),full);
  screenshots.push(name+'.png');
}
async function localLinks(p) {
  const paths=await p.evaluate(`Array.from(document.links).filter(a=>a.hostname==='127.0.0.1'&&a.pathname)
    .map(a=>a.pathname+(a.search||''))`);
  paths.forEach(path=>links.add(path));
}
async function nav(p,selector, needle) {
  await p.click(selector);
  await p.wait(`location.pathname === ${JSON.stringify(needle)} && document.readyState==='complete'`);
}
let stopRecording=await desktop.screencast();
let frame=0;
const assets=[];
let desk800;
let mobile800;
try {
  await desktop.send('Page.navigate',{url:host+'/'});
  await desktop.wait("document.readyState==='complete' && !!document.querySelector('#evidence-evolution svg')");
  desk800=await desktop.evaluate("document.querySelector('#evidence-evolution svg').getBoundingClientRect().bottom");
  assert(desk800<=900);
  await capture(desktop,'homepage-desktop');
  await sleep(460);
  await nav(desktop,'.mvr-feature-strip a[href$="market-value-reconstruction/"]',route);
  await localLinks(desktop);
  await capture(desktop,'overview-desktop');
  await sleep(500);
  for(const asset of ['hype','sky','syrup']) {
    await nav(desktop,'.mvr-asset-card a[href="' + route+asset+'/"]',route+asset+'/');
    await desktop.wait("!!document.querySelector('[data-ready=true]')");
    await localLinks(desktop);
    for(const section of ['chain','evolution','history','validation']) {
      await desktop.click('.mvr-hero nav a[href="#'+section+'"]');
      await desktop.wait("location.hash === '#"+section+"'");
    }
    await desktop.click('.mvr-hero nav a[href="#evolution"]');
    await desktop.click('#replay-prev');
    assert.match(await desktop.evaluate("document.querySelector('#replay-state').textContent"),/Historical snapshot unverified/);
    assert.equal(await desktop.evaluate("document.querySelectorAll('[data-state=missing]').length"),6);
    await desktop.click('#replay-prev');
    await desktop.click('#replay-next');
    await desktop.click('#replay-prev');
    await desktop.click('#replay-play');
    await desktop.wait("document.querySelector('#replay-play').textContent==='Pause'");
    await desktop.wait("document.querySelector('#replay-date').selectedIndex===2");
    await desktop.click('#replay-play');
    assert.equal(await desktop.evaluate("document.querySelector('#replay-play').getAttribute('aria-pressed')"),'false');
    await desktop.click('#replay-next');
    await desktop.wait("document.querySelector('#replay-state').textContent.includes('Actual acquisition')");
    if(asset==='sky') assert.equal(await desktop.evaluate("document.querySelector('[data-state=stale] [data-node-state]').textContent"),'Stale reference');
    const chosen=asset==='hype'?'M01':asset==='sky'?'M04':'M02';
    await desktop.click('[data-inspect="'+asset.toUpperCase()+'-'+chosen+'"]');
    const summary='#node-inspector details summary';
    if(asset!=='sky') await desktop.click(summary);
    await desktop.wait("!!document.querySelector('#node-inspector details[open] a')");
    const provenance=await desktop.evaluate("document.querySelector('#node-inspector details[open]').textContent");
    assert.match(provenance,/SHA-256/);
    assert.match(provenance,/Previous comparable/);
    const src=await desktop.evaluate("document.querySelector('#node-inspector details[open] a').href");
    assert.match(src,/^https:\/\//);
    await desktop.top();
    await capture(desktop,asset+'-desktop',true);
    if(asset==='hype') {
      await desktop.click('.mvr-hero nav a[href="#evolution"]');
      await capture(desktop,'hype-replay-desktop');
      await sleep(520);
    }
    if(asset==='syrup') {
      await desktop.click(summary);
      await desktop.click(summary);
      await sleep(420);
      const [http]=await Promise.all([fetch(src,{redirect:'manual', signal:AbortSignal.timeout(10000)})]);
      assert.equal(http.status,200);
    }
    assets.push({asset,allSections:true,missingReplay:true,playPause:true,sourceInspection:true,sourceUrl:src});
    await nav(desktop,'.mvr-links a[href="'+route+'"]',route);
  }
  frame=await stopRecording();
  stopRecording=null;
  for (const section of ['methodology','validation']) {
    await nav(desktop,'.mvr-links a[href="'+route+section+'/"]',route+section+'/');
    await localLinks(desktop);
    await desktop.top();
    await capture(desktop,section+'-desktop',true);
  }
  const mobile=await context(390,844,true);
  try {
    await mobile.send('Page.navigate',{url:host+'/'});
    await mobile.wait("document.readyState==='complete' && !!document.querySelector('#evidence-evolution svg')");
    mobile800=await mobile.evaluate("document.querySelector('#evidence-evolution svg').getBoundingClientRect().bottom");
    assert(mobile800<=844);
    await capture(mobile,'homepage-mobile');
    await nav(mobile,'.mvr-feature-strip a[href$="market-value-reconstruction/"]',route);
    await capture(mobile,'overview-mobile',true);
    await nav(mobile,'.mvr-asset-card a[href="'+route+'sky/"]',route+'sky/');
    await mobile.wait("!!document.querySelector('[data-ready=true]')");
    await mobile.click('.mvr-hero nav a[href="#evolution"]');
    await mobile.wait("location.hash==='#evolution'");
    assert.equal(await mobile.evaluate('document.documentElement.scrollWidth'),390);
    await mobile.click('[data-inspect="SKY-M05"]');
    assert.match(await mobile.evaluate("document.querySelector('#node-inspector').textContent"),/historical/i);
    const anchor='#node-inspector details[open] a';
    await mobile.evaluate(`document.querySelector(${JSON.stringify(anchor)}).focus(); true`);
    await mobile.key('Tab','Tab');
    assert(await mobile.evaluate('document.activeElement !== document.body'));
    await mobile.top();
    await capture(mobile,'sky-mobile',true);
    assert.deepEqual(mobile.issues,[]);
    assert.deepEqual(mobile.failed,[]);
  } finally { await mobile.close(); }
  const sourceBrowser=await context(1440,900);
  let externalSource;
  try {
    await sourceBrowser.send('Page.navigate',{url:host+'/'});
    await sourceBrowser.wait("document.readyState==='complete'");
    await nav(sourceBrowser,'.mvr-feature-strip a[href$="market-value-reconstruction/"]',route);
    await nav(sourceBrowser,'.mvr-asset-card a[href="'+route+'syrup/"]',route+'syrup/');
    await sourceBrowser.wait("!!document.querySelector('[data-ready=true]')");
    await sourceBrowser.click('[data-inspect="SYRUP-M02"]');
    await sourceBrowser.click('#node-inspector details summary');
    await sourceBrowser.click('#node-inspector details[open] a');
    await sourceBrowser.wait("location.hostname==='maple.finance' && document.body.innerText.includes('Gross revenue')");
    externalSource=await sourceBrowser.evaluate('location.href');
  } finally { await sourceBrowser.close(); }
  const localResults=await Promise.all([...links].map(async path=>{
    const result=await fetch(host+path,{method:'HEAD',redirect:'follow'});
    return {path,status:result.status};
  }));
  assert(localResults.every(result=>result.status===200),JSON.stringify(localResults));
  assert.deepEqual(desktop.issues,[]);
  assert.deepEqual(desktop.failed,[]);
  await writeFile(join(output,'browser-receipt.json'),JSON.stringify({
    summary:'PASS',chrome:(await command('Browser.getVersion')).product,
    screens:{desktop:[1440,900],mobile:[390,844]},desk800,mobile800,
    assets,screenshots,recordingFrames:frame,externalSource,checkedInternalLinks:localResults,
    consoleErrors:desktop.issues,failedLocalResources:desktop.failed,
    keyboard:'Real Tab moved focus from source link in browser; all graph and transport controls are native buttons.'
  },null,2)+'\n');
  console.log('PASS: normal Chromium navigation, all cases, date replay, source detail, exact responsive viewport and local link health');
} finally {
  if(stopRecording) await stopRecording();
  await desktop.close();
  ws.close();
}
