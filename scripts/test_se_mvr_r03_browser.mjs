import assert from 'node:assert/strict';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {join} from 'node:path';

const host = process.env.MVR_TEST_ORIGIN || 'http://127.0.0.1:8856';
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
  async function top(){await evaluate("window.scrollTo({top:0,behavior:'instant'})");}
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
  return {send,wait,click,top,screenshot,evaluate,close,issues,failed};
}

const result={origin:host,checks:[],screenshots:[]};
const save=async(page,name,full=false)=>{
  const file=name+'.png';
  await page.screenshot(join(output,file),full);
  result.screenshots.push(file);
};
for (const [mode,width,height] of [['desktop',1440,900],['mobile',390,844]]) {
  const page=await context(width,height,mode==='mobile');
  try {
    await page.send('Page.navigate',{url:host+'/'});
    await page.wait('document.readyState==="complete" && !!document.querySelector("#evidence-evolution svg")');
    assert(await page.evaluate('document.documentElement.scrollWidth===innerWidth'));
    await page.click('.mvr-feature-strip a[href$="market-value-reconstruction/"]');
    await page.wait('location.pathname==='+JSON.stringify(route));
    assert.equal(await page.evaluate("document.querySelectorAll('.atlas-overview [data-graph]').length"),3);
    await page.top();
    await save(page,mode+'-overview');
    for (const asset of ['HYPE','SKY','SYRUP']) {
      const key=asset.toLowerCase();
      await page.click('[data-overview="'+asset+'"] > a[href="'+route+key+'/"]');
      await page.wait('!!document.querySelector("[data-ready=true]")');
      await page.top();
      const bounds=await page.evaluate(`(() => {
        const svg = document.querySelector('.atlas-graph');
        const rect = svg.getBoundingClientRect();
        const nodes = [...svg.querySelectorAll('[data-node-value]')];
        return {bottom:rect.bottom,height:innerHeight,width:rect.width,overflow:document.documentElement.scrollWidth-innerWidth,
          widths:nodes.map(node=>node.getComputedTextLength()),values:nodes.map(node=>node.textContent)};
      })()`);
      assert(bounds.width>=300 && bounds.overflow===0 && bounds.bottom<=bounds.height,JSON.stringify(bounds));
      assert(bounds.values.some(value=>/[0-9]/.test(value)),JSON.stringify(bounds));
      assert(bounds.widths.every(width=>width<=102),JSON.stringify(bounds));
      await save(page,mode+'-'+key+'-graph');
      const metric=asset==='HYPE'?'HYPE-M03':asset==='SKY'?'SKY-M01':'SYRUP-M06';
      await page.click('[data-inspect="'+metric+'"]');
      await page.wait('document.querySelector("#node-inspector details[open]")?.innerText.includes("Source SHA-256")');
      assert(await page.evaluate('document.querySelector("#node-inspector details[open] a").href.startsWith("https://")'));
      await page.click('#replay-prev');
      assert(await page.evaluate('!document.querySelector("#replay-next").disabled'));
      await page.click('#replay-date [data-gap=true]');
      await page.wait('document.querySelector("#replay-state").textContent.includes("Unverified cutoff")');
      assert(await page.evaluate('[...document.querySelectorAll("[data-node-value]")].every(x=>x.textContent==="UNKNOWN")'));
      assert(await page.evaluate('[...document.querySelectorAll("[data-field=change]")].every(x=>x.textContent==="UNKNOWN")'));
      await page.click('#replay-reset');
      await page.wait('[...document.querySelectorAll("[data-node-value]")].some(x=>/[0-9]/.test(x.textContent))');
      assert(await page.evaluate('document.querySelectorAll("[data-threshold-distance]").length===2 && document.querySelector(".mvr-threshold-distance").innerText.includes("NOT_COMPUTABLE")'));
      assert(await page.evaluate('document.querySelector(".mvr-risk-panel").innerText.includes("−100%")'));
      await page.click('.atlas-price summary');
      assert(await page.evaluate('document.querySelector(".atlas-price").open && document.querySelector("[data-price-reference=BTC]")'));
      assert(await page.evaluate('document.querySelectorAll("[data-lane]").length===3 && !document.querySelector("svg [data-marker=event]")'));
      assert(await page.evaluate('document.querySelector("[data-outcome-status=UNREGISTERED]")!==null'));
      assert(await page.evaluate('document.documentElement.scrollWidth===innerWidth'));
      if(asset==='SKY') {await page.top();await save(page,mode+'-sky-full',true);}
      result.checks.push({mode,asset,graph:bounds,inspector:true,replay:true,cutoffUnknown:true,independentPriceReceipts:true,threshold:true});
      await page.click('.mvr-links a[href="'+route+'"]');
      await page.wait('location.pathname==='+JSON.stringify(route));
    }
    assert.deepEqual(page.issues,[]);
    assert.deepEqual(page.failed,[]);
  } finally { await page.close(); }
}
await writeFile(join(output,'browser.json'),JSON.stringify(result,null,2)+'\n');
ws.close();
