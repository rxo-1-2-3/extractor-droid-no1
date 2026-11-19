(() => {
  const panel = document.getElementById('watchPanel');
  const byId = id => document.getElementById(id);
  const controls = [...panel.querySelectorAll('button, input')];
  const status = byId('watchStatus');
  const list = byId('watchHistory');
  const interval = byId('watchInterval');
  const messages = {
    save: '見張り設定を保存しました。',
    log: '更新履歴を表示しました。'
  };
  async function request(url, data) {
    const response = await fetch(url, data === undefined ? undefined : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '操作に失敗しました。');
    return result;
  }
  function showHistory({ rows }) {
    const entries = rows.map(row => {
      const item = document.createElement('li');
      const targets = row.include?.join('、');
      const date = row.date || row.seen_at || '';
      item.textContent = [date, row.title, targets || row.label, row.fired || '記録済み'].filter(Boolean).join(' · ');
      return item;
    });
    if (!entries.length) {
      const item = document.createElement('li');
      item.textContent = '更新履歴はありません。';
      entries.push(item);
    }
    list.replaceChildren(...entries);
  }
  async function run(action) {
    controls.forEach(el => { el.disabled = true; });
    status.textContent = '処理中…';
    try {
      status.textContent = await action();
    } catch (error) {
      status.textContent = error.message || '見張りに失敗しました。';
    } finally {
      controls.forEach(el => { el.disabled = false; });
    }
  }
  const readHistory = () => request('/api/watch/log?limit=12');
  byId('watchSave').onclick = () => {
    if (!interval.reportValidity()) return;
    run(async () => {
      await request('/api/settings', {
        watch_enabled: byId('watchEnabled').checked,
        watch_autorun: byId('watchAutorun').checked,
        watch_interval_min: Number(interval.value)
      });
      return messages.save;
    });
  };
  byId('watchRefresh').onclick = () => run(async () => {
    showHistory(await readHistory());
    return messages.log;
  });
  byId('watchCheck').onclick = () => run(async () => {
    const result = await request('/api/watch/check', { autorun: byId('watchAutorun').checked });
    showHistory(await readHistory());
    const started = result.fired.filter(job => job.ok).length;
    const waiting = result.fired.filter(job => !job.ok).map(job => job.reason);
    return [
      `新着 ${result.new.length} 件`,
      `抽出開始 ${started} 件`,
      ...new Set(waiting)
    ].join(' · ');
  });
  run(async () => {
    const data = await readHistory();
    byId('watchEnabled').checked = data.settings.watch_enabled;
    byId('watchAutorun').checked = data.settings.watch_autorun;
    interval.min = data.min_interval;
    interval.value = Math.max(data.min_interval, data.settings.watch_interval_min);
    showHistory(data);
    return data.settings.watch_enabled ? '定期監視はオンです。' : '定期監視はオフです。';
  });
})();
