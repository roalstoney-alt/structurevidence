import assert from 'node:assert/strict';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {join} from 'node:path';

const host = process.env.MVR_TEST_ORIGIN || 'http://127.0.0.1:8852';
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
  async function resize(newWidth,newHeight,isMobile) {
    mobile=isMobile;
    await send('Emulation.setDeviceMetricsOverride',{width:newWidth,height:newHeight,deviceScaleFactor:1,mobile,
      screenWidth:newWidth,screenHeight:newHeight});
    await send('Emulation.setTouchEmulationEnabled',{enabled:mobile});
  }
  return {send,wait,click,key,top,screenshot,evaluate,close,issues,failed,height,width,screencast,resize};
}

const browser=await context(1440,900);
const assetKeys=['hype','sky','syrup'];
const fullEvidence = Object.fromEntries(await Promise.all(assetKeys.map(async key=>
  [key,await (await fetch(host+route+key+'/evidence.json')).json()])));
const repoMetricRegistry=JSON.parse(await readFile('ops/research/SE_MVR_001/SE_MVR_METRIC_REGISTRY.json'));
const expectedStates={hype:['PARTIALLY_VERIFIED','UNKNOWN','UNKNOWN','UNKNOWN','PARTIALLY_VERIFIED','UNKNOWN'],
  sky:['PARTIALLY_VERIFIED','UNKNOWN','UNKNOWN','PARTIALLY_VERIFIED','STALE','UNKNOWN'],
  syrup:['PARTIALLY_VERIFIED','PARTIALLY_VERIFIED','PARTIALLY_VERIFIED','PARTIALLY_VERIFIED','UNKNOWN','UNKNOWN']};
const saved=[];
const result={desktop:{},mobile:{},links:{},screenshots:saved};
const shot=async (mode,name,full=false)=>{
  const file=mode+'-'+name+'.png';
  await sleep(130);
  await browser.screenshot(join(output,file),full);
  saved.push(file);
};
const waitPath=(path)=>browser.wait('location.pathname==='+JSON.stringify(path)+' && document.readyState==="complete"');
const go=async (selector,path)=>{
  await browser.click(selector);
  await waitPath(path);
};
const overviewLink='.mvr-links a[href="'+route+'"]';
const viewport=(selector)=>browser.evaluate(`(() => {
  const element=document.querySelector(${JSON.stringify(selector)});
  const rect=element.getBoundingClientRect(); return {top:rect.top,bottom:rect.bottom,width:rect.width,h:innerHeight,w:innerWidth,
    overflow:document.documentElement.scrollWidth-innerWidth};
})()`);
const observe=()=>browser.evaluate(`[...document.querySelectorAll('[data-inspect]')].map(node=>({
  id:node.dataset.metric,state:node.dataset.state,box:[...node.querySelector('rect').attributes].slice(0,4).map(a=>a.value),
  edge:document.querySelector('[data-edge="'+node.dataset.metric+'"]').dataset.relation
}))`);
let stop=process.env.MVR_TEST_NO_RECORD ? null : await browser.screencast();
let frames=0;
try {
  for(const mode of ['desktop','mobile']) {
    const mobile=mode==='mobile';
    if(mobile) await browser.resize(390,844,true);
    await browser.send('Page.navigate',{url:host+'/'});
    await browser.wait('document.readyState==="complete" && !!document.querySelector("#evidence-evolution svg")');
    const old=await viewport('#evidence-evolution svg');
    assert(old.bottom<=old.h && old.top>=0 && old.overflow===0,JSON.stringify(old));
    await shot(mode,'homepage');
    await browser.click('.ev-navigation a[href="#evidence-evolution"]');
    await browser.wait("location.hash==='#evidence-evolution'");
    await sleep(900);
    await browser.top();
    const widthCheck=await browser.evaluate('document.documentElement.scrollWidth===innerWidth');
    assert(widthCheck);
    await go('.mvr-feature-strip a[href$="market-value-reconstruction/"]',route);
    await browser.top();
    const maps=await browser.evaluate(`[...document.querySelectorAll('.atlas-overview [data-graph]')].map(g=>{
      const r=g.getBoundingClientRect(); return {asset:g.dataset.graph,ids:[...g.querySelectorAll('[data-metric]')].map(n=>n.dataset.metric),
        states:[...g.querySelectorAll('[data-metric]')].map(n=>n.dataset.state),y:r.top,bottom:r.bottom,width:r.width};
    })`);
    assert.equal(maps.length,3);
    assert.equal(await browser.evaluate("document.querySelectorAll('main canvas,main [data-candlestick],main [data-trading]').length"),0);
    maps.forEach((m,i)=>{
      assert.equal(m.asset.toLowerCase(),assetKeys[i]);
      assert.deepEqual(m.ids,Object.keys(repoMetricRegistry).filter(k=>k.startsWith(m.asset+'-')));
      assert.deepEqual(m.states,expectedStates[assetKeys[i]]);
      assert(m.width>260);
      if(!mobile) assert(m.bottom<=900 && m.y>=0);
    });
    const visualDifference=await browser.evaluate(`(() => {
      const graph=document.querySelector('[data-graph=HYPE]');
      return [...['PARTIALLY_VERIFIED','UNKNOWN'].map(state=>{
        const node=graph.querySelector('[data-state="'+state+'"].atlas-node');
        const rect=getComputedStyle(node.querySelector('rect'));
        return {fill:rect.fill,strokeDasharray:rect.strokeDasharray,label:node.querySelector('[data-node-status]').textContent};
      })];
    })()`);
    assert.notEqual(visualDifference[0].fill,visualDifference[1].fill);
    assert.notEqual(visualDifference[0].strokeDasharray,visualDifference[1].strokeDasharray);
    assert.match(visualDifference[0].label,/Partial/); assert.match(visualDifference[1].label,/Unknown/);
    await shot(mode,'overview',mobile);
    result[mode].overview=maps;
    result[mode].preserved800=old;
    for(const key of assetKeys) {
      const asset=key.toUpperCase();
      const target=route+key+'/';
      await go('[data-overview="'+asset+'"] > a[href="'+target+'"]',target);
      await browser.wait("!!document.querySelector('[data-ready=true]')");
      await browser.top();
      const initial=await viewport('[data-graph="'+asset+'"]');
      assert(initial.top>=0 && initial.bottom<=initial.h && initial.overflow===0 && initial.width>=300,JSON.stringify(initial));
      const starting=await observe();
      assert.deepEqual(starting.map(row=>row.state),expectedStates[key]);
      const labels=await browser.evaluate(`[...document.querySelectorAll('.atlas-node-name')].map(node=>({
        height:node.getBoundingClientRect().height,text:[...node.querySelectorAll('tspan')].map(t=>t.getComputedTextLength())
      }))`);
      assert(labels.every(item=>item.height>=9 && item.text.every(w=>w<=103)),JSON.stringify(labels));
      await shot(mode,key+'-graph');
      await browser.click('.atlas-asset-head a[href="#evolution"]');
      await browser.wait("location.hash==='#evolution'");
      const evidenceGraph=fullEvidence[key];
      const metric=asset+(asset==='SYRUP'?'-M02':'-M01');
      await browser.click('[data-inspect="'+metric+'"]');
      const activeCapture=evidenceGraph.snapshots.find(s=>s.captured_at);
      const validRecord=activeCapture.evidence_ids.map(id=>evidenceGraph.nodes.find(n=>n.id===id).record).find(record=>record.metric_id===metric);
      const inspector=await browser.evaluate("document.querySelector('#node-inspector details[open]').innerText");
      for(const field of [validRecord.id,validRecord.definition,validRecord.unit,validRecord.sha256,validRecord.effective_at,validRecord.first_acquired_at,'Previous comparable'])
        assert(inspector.includes(field),field);
      const original=await browser.evaluate("document.querySelector('#node-inspector details[open] a').href");
      assert(original.startsWith('https://'));
      const risk=await browser.evaluate("document.querySelector('[data-risk]').textContent");
      if(key==='hype') {
        await shot(mode,'evidence-inspection');
        const disabled=await browser.evaluate("['prev','play','next'].every(id=>document.querySelector('#replay-'+id).disabled)");
        assert(disabled);
        await browser.click('#replay-date [data-gap="true"]');
        await browser.wait("document.querySelector('#replay-state').textContent.includes('Unverified cutoff')");
        const missing=await observe();
        assert(missing.every(row=>row.state==='UNKNOWN'));
        assert.deepEqual(missing.map(row=>[row.id,row.box]),starting.map(row=>[row.id,row.box]));
        assert.equal(await browser.evaluate("document.querySelector('[data-risk]').textContent"),risk);
        await shot(mode,'unverified-cutoff');
        await browser.click('#replay-reset');
        await browser.wait("document.querySelector('#replay-state').textContent.includes('Actual acquisition')");
        assert.deepEqual(await observe(),starting);
      }
      if(key==='sky') {
        const oldData=await browser.evaluate("document.querySelector('[data-metric=SKY-M05]').dataset.state");
        assert.equal(oldData,'STALE');
        await browser.click('.atlas-asset-head a[href="#history"]');
        await browser.click('.atlas-retro summary');
        assert.match(await browser.evaluate("document.querySelector('.atlas-retro').innerText"),/acquired after the historical cutoff/);
      }
      await browser.click('.atlas-asset-head a[href="#validation"]');
      await browser.wait("location.hash==='#validation'");
      const timeline=await browser.evaluate(`(() => {
        const t=document.querySelector('#validation');
        return {lanes:t.querySelectorAll('[data-lane]').length,observations:t.querySelectorAll('svg [data-marker=observation]').length,
          events:t.querySelectorAll('svg [data-marker=event]').length,outcomes:t.querySelectorAll('svg [data-marker=outcome]').length,
          text:t.innerText};
      })()`);
      assert.equal(timeline.lanes,3); assert.equal(timeline.observations,1); assert.equal(timeline.events,0); assert.equal(timeline.outcomes,0);
      assert.match(timeline.text,/Pending/); assert.match(timeline.text,/Unknown/); assert.match(timeline.text,/No registered crossing/);
      if(key==='hype') {
        await browser.click('.atlas-threshold summary');
        assert.equal(await browser.evaluate("document.querySelectorAll('.atlas-threshold[open] [data-outcome-status=UNKNOWN]').length"),3);
        await shot(mode,'structural-timeline',mobile);
      }
      result[mode][key]={initial,states:starting.map(row=>row.state),evidence:validRecord.id,
        sourceHref:original,timeline:{lanes:timeline.lanes,actualMarkers:timeline.observations,events:timeline.events,matureOutcomes:timeline.outcomes}};
      await go(overviewLink,route);
    }
    await go('.mvr-links a[href="'+route+'validation/"]',route+'validation/');
    await browser.wait("document.querySelectorAll('[data-timeline]').length===3");
    assert.equal(await browser.evaluate("document.querySelectorAll('svg [data-marker=event],svg [data-marker=outcome]').length"),0);
    await shot(mode,'validation',mobile);
  }
  assert.deepEqual(browser.issues,[]);
  assert.deepEqual(browser.failed,[]);
  if(stop){frames=await stop();stop=null;}
  result.chrome=(await command('Browser.getVersion')).product;
  result.recordingFrames=frames;
  result.issues=browser.issues;
  result.failedLocal=browser.failed;
  result.visualAcceptance={
    V01:'PASS',V02:'PASS',V03:'PASS',V04:'PASS',V05:'PASS',V06:'NOT_APPLICABLE_SINGLE_ACTUAL_CAPTURE',
    V07:'PASS',V08:'PASS',V09:'PASS',V10:'PASS_GEOMETRY_AND_GAP_RESET',V11:'PASS',
    V12:'PASS_REAL_EMPTY_STATE_FIXTURE_SEPARATE',V13:'PASS',V14:'PASS',V15:'PASS',V16:'PASS',
    V17:'CHECK_PACKAGED_COPY_SEPARATELY',
  };
  await writeFile(join(output,'browser.json'),JSON.stringify(result,null,2)+'\n');
  console.log('PASS: visual browser audit on both desktop and mobile; actual replay limited to one acquisition.');
} finally {
  if(stop) await stop();
  await browser.close();
  ws.close();
}
