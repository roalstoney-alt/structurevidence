/* SE-DDE-001: Node VM logic and generated DOM-string regression.
   Does not replace a browser / network inspection. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const root=path.resolve(__dirname,'..'), page='decision-workspace/800vdc/index.html';
const html=fs.readFileSync(path.join(root,page),'utf8');
const js=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]).filter(x=>!x.includes("'+"));
assert.equal(new Set(ids).size,ids.length);
const elements=new Map(),downloads=[],clips=[];
function el(id){if(!elements.has(id)) elements.set(id,{textContent:"",innerHTML:"",disabled:false,className:"",handlers:{},setAttribute(){},addEventListener(event,fn){this.handlers[event]=fn},focus(){},click(){downloads.push({href:this.href,name:this.download})},remove(){}});return elements.get(id)}
let payload;
const document={documentElement:{lang:'en'},getElementById:el,createElement:()=>el('a'),body:{appendChild(){}},querySelectorAll:()=>[]};
const sandbox={document,window:{addEventListener(){},print(){}},console,requestAnimationFrame:f=>f(),setTimeout(){},Blob:class{constructor(v){payload=v[0]}},URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},navigator:{clipboard:{writeText:async x=>clips.push(x)}}};
vm.createContext(sandbox);
function run(x){return vm.runInContext(x,sandbox)}
run(js);
assert.equal(run('lang'),'en');
assert.equal(run('ctx.goal'),'market');
assert.match(el('outcomeTitle').textContent,/public|reported|evidence/i);
let count=0;
for(const goal of ['market','pilot','procure']) for(const project of ['unknown','new','retrofit']) for(const continuity of ['unknown','strict','isolated']) for(const standard of ['unknown','independent','attributed']) for(const priority of ['unknown','reliability','economic','supplier','validation']) for(const timing of ['unknown','near','flexible']){
 const c={goal,project,continuity,standard,priority,timing};sandbox.c=c;
 const d=run('derive(c)');
 assert.equal(d.contextVerified,false);assert.equal(d.approvalAuthorized,false);
 assert.equal(d.publicState,'HUMAN-REVIEWED SINGLE-INSTANCE EVIDENCE');
 assert.equal(new Set(d.order).size,d.order.length);
 if(goal==='market'){assert.equal(d.top,null);assert.equal(d.action,'stop_narrow')}
 else{assert.ok(d.top);assert.equal(run('derive(c,{[derive(c).top]:"held"}).action'),'review_internal');assert.equal(run('derive(c,{[derive(c).top]:"absent"}).action'),'request_evidence');}
 count++;
}
assert.equal(count,1215);
assert.equal(run('feedbackData()'),null);
assert.equal(el('downloadFeedback').disabled,true);
for(const [id,value] of [['trial','real'],['role','owner'],['before','shortlist']]){
 el('baselineFields').handlers.change({target:{dataset:{feedback:id},value}})
}
el('saveBaseline').handlers.click();
assert.equal(run('baseline.early'),true);
el('scenarios').handlers.click({target:{dataset:{preset:'retrofit'}}});
assert.equal(run('ctx.goal'),'procure');
assert.equal(run('derive(ctx).top'),'continuity');
el('gates').handlers.change({target:{dataset:{av:'continuity'},value:'held'}});
assert.equal(run('derive(ctx,availability).action'),'review_internal');
assert.ok(run('exportData().gaps.every(g=>g.state==="OPEN_UNVERIFIED")'));
assert.equal(run('exportData().outcome.approval_authorized'),false);
el('contextForm').handlers.change({target:{matches:()=>true,name:'priority',value:'economic'}});
assert.equal(run('Object.keys(availability).length'),0);
assert.equal(run('scenario'),null);
for(const [id,value] of [['after','internal'],['effect','changed']])el('feedbackFields').handlers.change({target:{dataset:{feedback:id},value}});
assert.equal(el('copyFeedback').disabled,false);
const f=run('feedbackData()');assert.equal(f.decision_impact_verified,false);assert.equal(f.baseline_timing,'RECORDED_BEFORE_CONTEXT_CHANGE');assert.equal(f.category_changed,true);
assert.deepEqual(Object.keys(f).sort(),['schema','protocol','case_id','trial_kind','decision_role','before_action','after_action','reported_effect','baseline_timing','category_changed','context_mode','evidence_class','decision_impact_verified'].sort());
el('downloadFeedback').handlers.click();assert.equal(downloads.at(-1).name,'SE-DDE-001_800VDC_Feedback.json');assert.deepEqual(JSON.parse(payload),JSON.parse(JSON.stringify(f)));
el('exportJson').handlers.click();assert.equal(JSON.parse(payload).workspace_version,'0.2');
el('exportBrief').handlers.click();assert.match(payload,/PUBLIC BETA/);
el('langBtn').handlers.click();assert.equal(document.documentElement.lang,'zh-CN');assert.equal(run('feedbackData().before_action'),'shortlist');
el('tabs').handlers.click({target:{dataset:{tab:'history'}}});assert.match(el('evidenceContent').innerHTML,/timeline/);
(async()=>{
 await el('copyFeedback').handlers.click();assert.equal(JSON.parse(clips.at(-1)).reported_effect,'changed');
 sandbox.navigator.clipboard.writeText=async()=>{throw new Error('blocked')};await el('copyFeedback').handlers.click();assert.match(el('feedbackStatus').textContent,/下载/);
 el('reset').handlers.click();assert.equal(run('feedbackData()'),null);assert.equal(run('baseline'),null);assert.equal(run('contextTouched'),false);assert.equal(el('downloadFeedback').disabled,true);
 // Trial page intentionally does not load external assets or write/transfer state.
 assert.match(html,/connect-src 'none'/);assert.match(html,/form-action 'none'/);assert.match(html,/name="referrer" content="no-referrer"/);
 assert.doesNotMatch(js,/\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|localStorage|sessionStorage|indexedDB|document\.cookie)\b/);
 assert.doesNotMatch(html,/<(?:script|img|iframe|link)\b[^>]*(?:src=|rel="stylesheet")/i);
 assert.equal((html.match(/mailto:/g)||[]).length,1);
 assert.match(html,/mailto:support@structevidence\.com"/);
 for(const f of [page,'decision-workspace/index.html','index.html','cases/index.html','cases/800vdc/index.html','en/index.html','zh-cn/index.html','es/index.html']){
  assert.equal(fs.readFileSync(path.join(root,f),'utf8'),fs.readFileSync(path.join(root,'docs',f),'utf8'),f+' mirror');
  if(f!=='decision-workspace/index.html'&&f!==page)assert.match(fs.readFileSync(path.join(root,f),'utf8'),/href="\/decision-workspace\//);
 }
 console.log('PASS: '+count+' context combinations; interaction handlers; exports, bilingual state, feedback, reset, CSP/static privacy and 8 mirror pairs. Browser/network not tested.');
})().catch(e=>{console.error(e);process.exitCode=1});
