'use strict';
const evolution = document.querySelector('[data-mvr-asset]');

if (evolution) {
  const select = document.querySelector('#replay-date');
  const previous = document.querySelector('#replay-prev');
  const next = document.querySelector('#replay-next');
  const play = document.querySelector('#replay-play');
  const state = document.querySelector('#replay-state');
  const inspector = document.querySelector('#node-inspector');
  const buttons = [...evolution.querySelectorAll('[data-inspect]')];

  const ele = (tag, content) => {
    const element = document.createElement(tag);
    element.textContent = content;
    return element;
  };
  const addLink = (href, label) => {
    const link = ele('a', label);
    link.href = href;
    return link;
  };
  const formatValue = row => {
    const [whole, fraction] = String(row.normalized_value).split('.');
    return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
      + (fraction ? '.' + fraction.slice(0, 4) : '') + ' ' + row.unit;
  };

  async function start() {
    const response = await fetch('evidence.json');
    if (!response.ok) throw new Error('Evidence graph unavailable');
    const graph = await response.json();
    if (graph.asset !== evolution.dataset.mvrAsset || !Array.isArray(graph.snapshots)) {
      throw new Error('Unexpected research registry');
    }
    const byId = new Map(graph.nodes.map(node => [node.id, node]));
    let position = graph.snapshots.length - 1;
    let selectedMetric = null;
    let timer = null;

    function records(metric) {
      return graph.snapshots[position].evidence_ids
        .map(id => byId.get(id).record)
        .filter(record => record.metric_id === metric);
    }

    function showInspector(metric) {
      if (!metric) return;
      selectedMetric = metric;
      const related = records(metric);
      inspector.replaceChildren(ele('h3', graph.metrics[metric].label));
      buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.inspect === metric)));
      if (!related.length) inspector.append(ele('p', 'No comparable observation is recorded for this metric at the selected date.'));
      for (const row of related) {
        const details = document.createElement('details');
        details.open = related.length === 1;
        details.append(ele('summary', row.measure.replaceAll('_', ' ') + ' · ' + formatValue(row)));
        const fields = document.createElement('dl');
        fields.className = 'mvr-detail';
        const relationships = graph.edges.filter(edge => edge.from === row.id)
          .map(edge => edge.type + ' → ' + (byId.get(edge.to)?.label || edge.to)).join(' · ');
        const fieldData = {
          'Evidence ID': row.id, 'Original value': row.original_value,
          'Normalized value': row.normalized_value + ' ' + row.unit, 'Effective observation': row.effective_at,
          'Source published': row.published_at, 'First acquired': row.first_acquired_at, 'Last verified': row.last_verified_at,
          'Previous comparable': row.previous_comparable || 'Unavailable', 'Source status': row.status.replaceAll('_', ' '),
          'Relationships': relationships, 'Revision': row.supersedes || 'No superseding record', 'Source SHA-256': row.sha256,
        };
        for (const [key, val] of Object.entries(fieldData)) fields.append(ele('dt', key), ele('dd', val));
        details.append(fields, ele('p', row.limitations));
        const endpoint = row.source_id.startsWith('eth-')
          ? 'https://ethereum.org/en/developers/docs/apis/json-rpc/#eth_call'
          : row.source_id.startsWith('hyper-')
            ? 'https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint'
            : row.url;
        details.append(addLink(endpoint, 'Open original source'), ele('p', 'Response endpoint: ' + row.url));
        inspector.append(details);
      }
      const rules = graph.thresholds.filter(rule => rule.metric_id === metric);
      for (const rule of rules) {
        inspector.append(ele('p', rule.id + ' · Missing comparable evidence; first crossing and outcome unavailable. ' + rule.eligibility));
      }
    }

    function stop() {
      if (timer !== null) clearInterval(timer);
      timer = null;
      play.textContent = 'Play';
      play.setAttribute('aria-pressed', 'false');
    }

    function render() {
      const snapshot = graph.snapshots[position];
      select.value = snapshot.id;
      previous.disabled = position === 0;
      next.disabled = position === graph.snapshots.length - 1;
      state.textContent = snapshot.captured_at
        ? 'Actual acquisition completed ' + snapshot.captured_at + '. Captured after the intended daily cutoff.'
        : 'Historical snapshot unverified. No observation is carried into this cutoff.';
      for (const button of buttons) {
        const matched = records(button.dataset.inspect);
        const stale = matched.length && matched.every(record => record.status === 'STALE_HISTORICAL_REFERENCE');
        const tag = !matched.length ? 'Missing' : stale ? 'Stale reference' : matched.some(record =>
          record.status === 'VERIFIED_CHAIN_READ') ? 'Finalized chain read' : 'Attributed capture';
        button.closest('[data-metric]').dataset.state = !matched.length ? 'missing' : stale ? 'stale' : 'observed';
        button.querySelector('[data-summary]').textContent = matched.length
          ? matched[0].measure.replaceAll('_', ' ') + ' · ' + formatValue(matched[0])
          : 'No observation at this date';
        button.querySelector('[data-node-state]').textContent = tag;
      }
      showInspector(selectedMetric);
    }

    select.addEventListener('change', () => { stop(); position = select.selectedIndex; render(); });
    previous.addEventListener('click', () => { stop(); position--; render(); });
    next.addEventListener('click', () => { stop(); position++; render(); });
    play.addEventListener('click', () => {
      if (timer !== null) { stop(); return; }
      if (position === graph.snapshots.length - 1) { position = 0; render(); }
      play.textContent = 'Pause';
      play.setAttribute('aria-pressed', 'true');
      timer = setInterval(() => {
        position++;
        render();
        if (position === graph.snapshots.length - 1) stop();
      }, 1400);
    });
    buttons.forEach(button => button.addEventListener('click', () => showInspector(button.dataset.inspect)));
    document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
    render();
    evolution.dataset.ready = 'true';
  }

  start().catch(() => {
    state.textContent = 'Interactive replay is unavailable. The dated record and source register remain accessible below.';
    [select, previous, next, play].forEach(control => { control.disabled = true; });
  });
}
