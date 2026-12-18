'use strict';
// Preserve access to the fixed review when the collector regenerates the overview.
if (document.querySelector('.atlas-overview')) {
  const intro = document.querySelector('header.atlas-landing h1 + p');
  const href = '/research/market-value-reconstruction/reviews/2026-12-18/';
  if (intro && !intro.querySelector('a')) {
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.dataset.mvrReview = '2026-12-18';
    anchor.textContent = '10–18 Dec 2026 · DAI and USDS supply rose 4.46% over eight days →';
    if (intro.textContent.trim() === 'Trace what was observed across HYPE, SKY and SYRUP, and where evidence stops.') intro.replaceChildren(anchor);
    else intro.append(' ', anchor);
  }
  const note = document.querySelector('.atlas-legend + .mvr-section h2 + p');
  if (note && note.textContent.trim() === 'Manual captures on 9 December followed the 00:00 UTC cutoff. They cover one UTC observation date. Historical reconstructions remain separate from synchronized observations.') {
    note.textContent = 'The three manual captures on 9 Dec 2026 cover one UTC date. Later daily captures appear on the asset timelines. Each graph shows its own capture date and counts only groups with a public reading.';
  }
}

const evolution = document.querySelector('[data-mvr-asset]');

if (evolution) {
  const model = JSON.parse(document.querySelector('#atlas-data').textContent);
  const dates = [...document.querySelectorAll('#replay-date [data-date]')];
  const [previous, play, next, reset] = ['prev','play','next','reset'].map(id => document.querySelector('#replay-' + id));
  const state = document.querySelector('#replay-state');
  const inspector = document.querySelector('#node-inspector');
  const buttons = [...evolution.querySelectorAll('[data-inspect]')];
  const captures = new Map(model.captures.map(shot => [shot.id, shot]));
  const slots = model.real_replay;
  let selected = model.default;
  let metric = null;
  let timer = null;
  let byId = new Map();

  const ele = (tag,text) => {
    const item = document.createElement(tag);
    item.textContent = text;
    return item;
  };
  const link = (url,label) => {
    const anchor = ele('a',label);
    anchor.href=url;
    return anchor;
  };
  const documentation = {
    'eth-supplies':'https://ethereum.org/en/developers/docs/apis/json-rpc/#eth_call',
    'hyper-spot':'https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot',
    'hyper-perp':'https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals',
  };
  const title = key => key.replaceAll('_',' ').toLowerCase();
  const fieldBlock = fields => {
    const dl = document.createElement('dl');
    dl.className='mvr-detail';
    for (const [key,value] of Object.entries(fields)) dl.append(ele('dt',key),ele('dd',value));
    return dl;
  };

  function inspect(graph, id) {
    metric=id;
    const group=captures.get(selected).groups[id];
    const label=graph.metrics[id].label;
    inspector.replaceChildren(ele('h3',label),ele('p',title(group.state) + ' · ' + group.relationships.join(' / ')));
    buttons.forEach(button => {
      if(button.dataset.inspect===id) button.setAttribute('aria-current','true');
      else button.removeAttribute('aria-current');
    });
    const shot = captures.get(selected);
    const daily = /^daily-(\d{4}-\d{2}-\d{2})$/.exec(shot.id);
    if (daily) {
      const value = group.public_measurement;
      const date = daily[1];
      if (value && value.metric_id === id) {
        inspector.append(fieldBlock({
          'Metric':id, 'Value':value.value+' '+value.unit,
          'Change':value.absolute_change+' '+value.unit,
          'Effective':value.effective_at, 'First acquired':value.first_acquired_at,
          'Scope':value.scope_id, 'Ethereum block':value.eth_block, 'Block hash':value.eth_block_hash
        }));
        if (value.scope_id === 'DAI-USDS-ISSUER-SUM') {
          inspector.append(ele('p','Gross DAI and USDS supply on Ethereum. Reserve and escrow balances may be included. Cash flows are unmeasured.'));
        } else if (value.measure === 'ethereum_total_supply') {
          inspector.append(ele('p','The contract reports total supply. Holder counts and immediately available liquidity require separate evidence.'));
        }
      } else if (!group.ids.length) {
        const flag = shot.daily_status?.slots?.[id];
        const message = flag === 'STALE' ? 'The source is stale for this date.'
          : flag === 'OBSERVED' ? 'The collector observed this field. No numerical value is public for this date.'
          : 'The daily record has no comparable public value for this metric.';
        inspector.append(ele('p',message));
      }
      inspector.append(link('../daily/'+date+'.json','Public record · '+date+' UTC'));
    } else if (!group.ids.length) {
      inspector.append(ele('p','No observation supports this metric at the selected date.'));
    }
    for (const ident of group.ids) {
      const row=byId.get(ident).record;
      const details=document.createElement('details');
      details.className='mvr-source';
      details.open=ident===group.ids[0];
      details.append(ele('summary',row.measure.replaceAll('_',' ') + ' · ' + row.normalized_value + ' ' + row.unit));
      const prior=byId.get(row.previous_comparable)?.record;
      const edges=graph.edges.filter(edge=>edge.from===row.id).map(edge=>edge.type + ' → ' + (byId.get(edge.to)?.label || edge.to));
      details.append(fieldBlock({
        'Evidence ID':row.id,'Definition':row.definition,'Unit':row.unit,'Original value':row.original_value,
        'Effective observation':row.effective_at,'Source published':row.published_at,'First acquired':row.first_acquired_at,
        'Last verified':row.last_verified_at,'Previous comparable':prior ? prior.normalized_value + ' ' + prior.unit + ' · ' + prior.id : (row.previous_comparable || 'Unavailable'),
        'Verification':title(row.status),'Relations':edges.join(' · '),'Source SHA-256':row.sha256,
        'Supersedes':row.supersedes || 'None',
      }),ele('p',row.limitations),
      link(documentation[row.source_id] || row.url,'Open original source'),
      ele('p','Response endpoint: '+row.url));
      inspector.append(details);
    }
    for (const rule of graph.thresholds.filter(row=>row.metric_id===id)) {
      inspector.append(ele('p',rule.id+' · '+rule.eligibility));
    }
  }

  function stop() {
    if(timer!==null) clearInterval(timer);
    timer=null;
    play.textContent='Play';
    play.setAttribute('aria-pressed','false');
  }

  function render(graph) {
    const shot=captures.get(selected);
    dates.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.date===selected)));
    evolution.dataset.snapshot=selected;
    state.textContent=shot.captured_at
      ? 'Actual acquisition · '+new Date(shot.captured_at).toLocaleString('en-GB',{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'UTC'})+' UTC'
      : 'Unverified cutoff · no actual observation at '+shot.intended_cutoff+'.';
    const index=slots.indexOf(selected);
    const real=slots.length>1;
    previous.disabled=!real || index <= 0;
    next.disabled=!real || index < 0 || index>=slots.length-1;
    play.disabled=!real;
    reset.disabled=selected===model.default && timer===null;
    for(const button of buttons) {
      const id=button.dataset.inspect;
      const group=shot.groups[id];
      const [symbol,tag]=model.states[group.state];
      button.dataset.state=group.state;
      button.querySelector('title').textContent=graph.metrics[id].label+' · '+title(group.state);
      button.setAttribute('aria-label',graph.metrics[id].label+' · '+title(group.state));
      button.querySelector('[data-node-status]').textContent=symbol+' '+tag;
      button.querySelector('[data-node-value]').textContent=group.reading.compact;
      button.setAttribute('aria-label',graph.metrics[id].label+' · '+group.reading.value+' · '+title(group.state));
      const reading=evolution.querySelector('[data-reading="'+id+'"]');
      for (const item of reading.querySelectorAll('[data-field]')) item.textContent=group.reading[item.dataset.field];
      const edge=evolution.querySelector('[data-edge="'+id+'"]');
      edge.dataset.state=group.state;
      edge.dataset.relation=group.relationships.join(' / ');
      edge.querySelector('title').textContent=edge.dataset.relation+' · '+id+' to '+model.claim;
    }
    if(metric) inspect(graph,metric);
  }

  async function start() {
    const response=await fetch('evidence.json');
    if(!response.ok) throw new Error('Evidence graph unavailable');
    const graph=await response.json();
    if(graph.asset!==model.asset || graph.asset!==evolution.dataset.mvrAsset) throw new Error('Evidence graph asset mismatch');
    byId=new Map(graph.nodes.map(node=>[node.id,node]));
    for(const shot of captures.values()) {
      for(const [id,group] of Object.entries(shot.groups)) {
        if(!group.ids.every(evidence=>byId.get(evidence)?.record?.metric_id===id)) throw new Error('Evidence is not bound to its registered slot');
      }
    }
    const move=(id)=>{ stop(); selected=id; render(graph); };
    dates.forEach(button=>button.addEventListener('click',()=>move(button.dataset.date)));
    previous.addEventListener('click',()=>move(slots[slots.indexOf(selected)-1]));
    next.addEventListener('click',()=>move(slots[slots.indexOf(selected)+1]));
    reset.addEventListener('click',()=>move(model.default));
    buttons.forEach(button=>button.addEventListener('click', event => {
      event.preventDefault();
      inspect(graph,button.dataset.inspect);
      if(window.matchMedia('(max-width: 760px)').matches) inspector.scrollIntoView({block:'nearest',behavior:'instant'});
    }));
    play.addEventListener('click',()=>{
      if(timer!==null) { stop(); render(graph); return; }
      if(slots.length<2) return;
      if(!slots.includes(selected) || selected===slots.at(-1)) selected=slots[0];
      play.textContent='Pause';
      play.setAttribute('aria-pressed','true');
      timer=setInterval(()=>{
        selected=slots[slots.indexOf(selected)+1];
        if(selected===slots.at(-1)) stop();
        render(graph);
      },1700);
      render(graph);
    });
    document.addEventListener('visibilitychange',()=>{if(document.hidden){stop();render(graph);}});
    render(graph);
    evolution.dataset.ready='true';
  }

  start().catch(error=>{
    state.textContent='Interactive replay unavailable. Use the initial graph and the source records below.';
    console.error(error.message);
    [...dates,previous,play,next,reset].forEach(control=>{control.disabled=true;});
  });
}
