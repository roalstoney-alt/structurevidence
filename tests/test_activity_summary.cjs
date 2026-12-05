const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('assets/product.js','utf8').split('const activitySummary =')[1];
const feed = JSON.parse(fs.readFileSync('changes.json','utf8'));
async function render(data, ok=true) {
  const nodes = Object.fromEntries(['cases','verified','attributed','evidence','unknowns','states'].map(k=>[k,{textContent:'—'}]));
  const status = {textContent:''};
  const summary = {dataset:{source:'/changes.json'},querySelector:s=>nodes[s.match(/"(.*?)"/)[1]],querySelectorAll:()=>Object.values(nodes)};
  const ctx = {document:{querySelector:s=>s==='[data-activity-summary]'?summary:status},fetch:async()=>({ok,json:async()=>data}),Date};
  vm.runInNewContext('const activitySummary ='+source,ctx);
  await new Promise(setImmediate);
  return {values:Object.values(nodes).map(x=>x.textContent),status:status.textContent};
}
async function renderResearch(data) {
  const count = {textContent:'4'};
  const latest = {href:'/research/daily/records/lr-coverage-2026-12-05/',textContent:'Latest published research record'};
  const root = {dataset:{researchSource:'/research/daily/feed.json'},querySelector:s=>s.includes('count') ? count : latest};
  const script = fs.readFileSync('assets/product.js','utf8').split('const researchActivity =')[1].split('const activitySummary =')[0];
  const ctx = {document:{querySelector:()=>root},fetch:async()=>({ok:true,json:async()=>data})};
  vm.runInNewContext('const researchActivity ='+script,ctx);
  await new Promise(setImmediate);
  return {count,latest};
}
(async()=>{
  let r=await render(feed);assert.deepEqual(r.values,['3','5','1','1','0','1']);
  assert.match(r.status,/INCOMPLETE COVERAGE/);assert.match(r.status,/2026-09-01 to 2026-11-02/);
  assert.doesNotMatch(r.status,/Metadata predates/);
  r=await render({...feed,generated_at:'2026-09-29'});
  assert.match(r.status,/Metadata predates/);
  r=await render({...feed,generated_at:'2026-12-05TxxZ'});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render(null,false);assert.ok(r.values.every(v=>v==='Unavailable'));assert.match(r.status,/unknown, not zero/);
  r=await render({...feed,changes:[...feed.changes,feed.changes[0]]});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render({...feed,changes:[{...feed.changes[0],unknowns_resolved:null}]});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render({...feed,changes:[{...feed.changes[0],date:'2026-02-30'}]});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render({...feed,changes:[{...feed.changes[0],type:'DRAFT'}]});assert.ok(r.values.every(v=>v==='Unavailable'));
  const state = feed.changes.find(row=>row.type==='STATE_CHANGE');
  const verified = feed.changes.find(row=>row.type==='VERIFIED_EVENT');
  r=await render({...feed,changes:[state,{...state,id:'same-evidence'}]});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render({...feed,changes:[{...verified,qualifying_evidence_added:1}]});assert.ok(r.values.every(v=>v==='Unavailable'));
  r=await render({...feed,changes:[]});assert.deepEqual(r.values,['0','0','0','0','0','0']);assert.match(r.status,/INCOMPLETE/);
  const home = fs.readFileSync('index.html','utf8');
  const rendered = await render(feed);
  assert.deepEqual([...home.matchAll(/data-activity="[^"]+">([0-9]+)<\/strong>/g)].map(m=>m[1]), rendered.values);
  assert.equal(fs.readFileSync('assets/product.js','utf8'),fs.readFileSync('docs/assets/product.js','utf8'));
  assert.equal(fs.readFileSync('index.html','utf8'),fs.readFileSync('docs/index.html','utf8'));
  const research = JSON.parse(fs.readFileSync('research/daily/feed.json','utf8'));
  const later = {id:'lr-next-coverage',url:'https://structurevidence.org/research/daily/records/lr-next-coverage/'};
  const live = await renderResearch({...research, records:[later,...research.records]});
  assert.equal(live.count.textContent, String(research.records.length + 1));
  assert.equal(live.latest.href, '/research/daily/records/lr-next-coverage/');
  const invalid = await renderResearch({...research, records:[{...later,url:'https://example.org/'}]});
  assert.equal(invalid.latest.textContent, 'Last verified research record');
  assert.equal(invalid.latest.href, '/research/daily/records/lr-coverage-2026-12-05/');
  console.log('PASS: recorded totals; event date range; incomplete coverage; old metadata warning; failed fetch; duplicates; missing counts; invalid dates; drafts; empty feed; research link refresh and invalid target handling; mirror parity');
})().catch(e=>{console.error(e);process.exit(1)});
