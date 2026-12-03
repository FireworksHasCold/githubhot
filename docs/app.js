(function () {
  const $ = id => document.getElementById(id);

  function readLocal(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      return value === null || value === undefined ? fallback : value;
    } catch {
      return fallback;
    }
  }

  function persist(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      $('status').textContent = '浏览器暂不允许本地保存，收藏将在本次打开期间保留。';
    }
  }

  let favorites = readLocal('githubhot-favorites', {});
  let reads = readLocal('githubhot-reads', {});
  if (!favorites || Array.isArray(favorites) || typeof favorites !== 'object') favorites = {};
  if (!reads || Array.isArray(reads) || typeof reads !== 'object') reads = {};

  let archive = [];
  let data = null;
  let tab = 'overall';
  let focusOnly = false;
  let requestVersion = 0;

  const savedTheme = readLocal('githubhot-theme', 'auto');
  $('theme').value = ['light', 'dark'].includes(savedTheme) ? savedTheme : 'auto';

  function applyTheme() {
    document.documentElement.dataset.theme = $('theme').value;
    persist('githubhot-theme', $('theme').value);
  }
  applyTheme();
  $('theme').addEventListener('change', applyTheme);

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function externalUrl(raw) {
    try {
      const url = new URL(raw);
      return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
    } catch {
      return null;
    }
  }

  function action(label, pressed, callback) {
    const button = element('button', label);
    button.type = 'button';
    button.setAttribute('aria-pressed', String(pressed));
    button.addEventListener('click', callback);
    return button;
  }

  function renderCard(p, index) {
    const card = element('article', undefined, 'card' + (reads[p.full_name] ? ' read' : ''));
    const head = element('div', undefined, 'card-head');
    head.append(
      element('span', String(index + 1).padStart(2, '0'), 'rank'),
      element('h2', p.full_name),
      element('span', `+${Number(p.stars_today || 0).toLocaleString()} 今日 Star`, 'growth')
    );
    card.append(head);

    const tags = element('div', undefined, 'tags');
    for (const c of p.categories || []) {
      tags.append(element('span', c, 'badge' + (c === 'AI 应用' ? ' ai' : c === '效率工具' ? ' eff' : '')));
    }
    tags.append(element('span', `${p.language || '未标注语言'} · ★ ${Number(p.stars_total || 0).toLocaleString()}`, 'badge'));
    card.append(tags, element('p', p.zh_tagline, 'tagline'), element('p', p.zh_summary, 'summary'));

    if (p.source === 'github_search_fallback') {
      card.append(element('p', '补充来源：近 14 天新建高星项目；今日增星未知。', 'muted'));
    }

    const details = element('details');
    details.append(element('summary', '展开速读与原文'));
    const list = element('ul');
    for (const h of p.highlights || []) list.append(element('li', h));
    details.append(
      list,
      element('p', `适用人群：${p.suitable_for || '关注开源项目的读者'}`),
      element('p', `原文简介：${p.description_raw || '暂无简介'}`)
    );
    details.addEventListener('toggle', () => {
      card.classList.toggle('expanded', details.open);
    });
    card.append(details);

    const actions = element('div', undefined, 'actions');
    actions.append(
      action(favorites[p.full_name] ? '已收藏' : '收藏', Boolean(favorites[p.full_name]), () => {
        if (favorites[p.full_name]) delete favorites[p.full_name];
        else favorites[p.full_name] = p;
        persist('githubhot-favorites', favorites);
        render();
      }),
      action(reads[p.full_name] ? '已读 ✓' : '标记已读', Boolean(reads[p.full_name]), () => {
        reads[p.full_name] = !reads[p.full_name];
        persist('githubhot-reads', reads);
        render();
      })
    );
    const url = externalUrl(p.url);
    if (url) {
      const link = element('a', '直达 GitHub ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      actions.append(link);
    }
    card.append(actions);
    return card;
  }

  function renderRepeating() {
    const bar = $('repeating');
    const items = data && Array.isArray(data.repeating_hot) ? data.repeating_hot : [];
    bar.hidden = tab === 'favorites' || !items.length;
    bar.replaceChildren();
    if (bar.hidden) {
      bar.open = false;
      return;
    }
    const days = Number((data.stats || {}).cooldown_days || 0);
    bar.append(element('summary', `仍在霸榜（${items.length} 个熟面孔近 ${days} 天已推荐，今日已自动让位）· 展开查看`));
    const list = element('ul', undefined, 'repeating-list');
    for (const p of items) {
      const row = element('li');
      const url = externalUrl(p.url);
      const name = element(url ? 'a' : 'span', p.full_name, 'repeating-name');
      if (url) {
        name.href = url;
        name.target = '_blank';
        name.rel = 'noopener noreferrer';
      }
      row.append(name, element('span', `连霸第 ${Number(p.streak_days || 2)} 天`, 'badge'),
        element('span', `+${Number(p.stars_today || 0).toLocaleString()} 今日 Star`, 'repeating-growth'));
      for (const category of p.categories || []) {
        row.append(element('span', category, 'badge' + (category === 'AI 应用' ? ' ai' : category === '效率工具' ? ' eff' : '')));
      }
      list.append(row);
    }
    bar.append(list);
  }

  function render() {
    renderRepeating();
    const query = $('search').value.trim().toLowerCase();
    const pool = tab === 'favorites'
      ? Object.values(favorites)
      : (data && data[tab === 'focus' ? 'focus_top5' : 'overall_top5']) || [];
    const items = pool.filter(p =>
      p &&
      (!focusOnly || p.focus_match) &&
      [p.full_name, p.language, ...(p.categories || []), ...(p.topics || []), p.zh_tagline, p.zh_summary]
        .join(' ')
        .toLowerCase()
        .includes(query)
    );
    $('cards').replaceChildren(...items.map(renderCard));
    $('status').textContent = items.length
      ? ''
      : tab === 'favorites'
        ? '还没有匹配的收藏。点项目卡片上的“收藏”，即可保留项目。'
        : '当前没有匹配项目，试试其他关键词或日期。';
    const position = archive.findIndex(r => r.date === $('date').value);
    $('previous').disabled = position < 0 || position >= archive.length - 1;
    $('next').disabled = position <= 0;
  }

  async function getJson(path) {
    const response = await fetch(path, { cache: 'no-cache' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function loadDate() {
    const version = ++requestVersion;
    $('status').textContent = '正在加载热榜…';
    $('cards').replaceChildren();
    $('repeating').hidden = true;
    $('repeating').open = false;
    try {
      const row = archive.find(r => r.date === $('date').value);
      if (!row || !/^daily\/\d{4}-\d{2}-\d{2}\.json$/.test(row.file)) {
        throw new Error('无效归档路径');
      }
      const result = await getJson('data/' + row.file);
      if (version !== requestVersion) return;
      data = result;
      $('meta').textContent = `${data.date} · ${data.stats.trending_pool_size} 个候选 · ${
        data.source === 'github_search_fallback' ? 'GitHub Search 兜底榜（今日增星未知）' : 'GitHub Trending 日榜'
      } · 中文速读供选型参考`;
      if ((data.stats || {}).filtered_recent_count > 0) {
        $('meta').textContent += ` · 已过滤 ${data.stats.filtered_recent_count} 个近期熟面孔`;
      }
      render();
    } catch {
      if (version === requestVersion) showError();
    }
  }

  function showError() {
    data = null;
    $('repeating').hidden = true;
    $('cards').replaceChildren();
    $('status').textContent = location.protocol === 'file:'
      ? '直接双击 HTML 文件无法读取榜单数据。请在项目目录运行 python scripts/serve.py，再访问 http://127.0.0.1:8787/。'
      : '暂时无法读取榜单。首次使用请先运行采集：python scripts/run_daily.py --no-push；也可稍后刷新重试。';
  }

  document.querySelectorAll('[data-tab]').forEach(button => {
    button.addEventListener('click', () => {
      tab = button.dataset.tab;
      document.querySelectorAll('[data-tab]').forEach(other => {
        other.setAttribute('aria-pressed', String(other === button));
      });
      render();
    });
  });

  $('focus-only').addEventListener('click', () => {
    focusOnly = !focusOnly;
    $('focus-only').setAttribute('aria-pressed', String(focusOnly));
    render();
  });

  $('search').addEventListener('input', render);
  $('date').addEventListener('change', loadDate);

  for (const [id, direction] of [['previous', 1], ['next', -1]]) {
    $(id).addEventListener('click', () => {
      const nextIndex = archive.findIndex(r => r.date === $('date').value) + direction;
      if (archive[nextIndex]) {
        $('date').value = archive[nextIndex].date;
        loadDate();
      }
    });
  }

  async function init() {
    if (location.protocol === 'file:') {
      showError();
      return;
    }
    try {
      const index = await getJson('data/index.json');
      archive = index.dates || [];
      if (!archive.length) throw new Error('empty');
      for (const row of archive) {
        const option = element('option', row.date);
        option.value = row.date;
        $('date').append(option);
      }
      await loadDate();
    } catch {
      showError();
    }
  }

  init();
})();
