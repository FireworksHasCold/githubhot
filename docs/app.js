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

  let edition = 'weekly';
  let weeklyArchive = [];
  let dailyArchive = [];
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

  function currentArchive() {
    return edition === 'weekly' ? weeklyArchive : dailyArchive;
  }

  function formatGrowthLabel(p, isWeeklyCard) {
    if (isWeeklyCard) {
      const wk = Number(p.stars_week || p.daily_stars_sum || 0);
      return wk > 0 ? `+${wk.toLocaleString()} 本周 Star` : `累计 ${Number(p.stars_total || 0).toLocaleString()} ★`;
    }
    if (p.source === 'github_search_fallback') {
      return `累计 ${Number(p.stars_total || 0).toLocaleString()} ★`;
    }
    return `+${Number(p.stars_today || 0).toLocaleString()} 今日 Star`;
  }

  function renderCard(p, index) {
    const isWeeklyCard = edition === 'weekly' || Boolean(p.stars_week || p.return_note);
    const cardClass = [
      'card',
      reads[p.full_name] ? 'read' : '',
      p.is_return ? 'return-hit' : '',
      isWeeklyCard ? '' : 'compact',
    ].filter(Boolean).join(' ');
    const card = element('article', undefined, cardClass);

    const head = element('div', undefined, 'card-head');
    head.append(
      element('span', String(index + 1).padStart(2, '0'), 'rank'),
      element('h2', p.full_name),
      element('span', formatGrowthLabel(p, isWeeklyCard), 'growth')
    );
    card.append(head);

    const tags = element('div', undefined, 'tags');
    if (p.is_return) {
      tags.append(element('span', `🔥 ${p.return_note || '持续火爆 · 重磅返场'}`, 'badge hot'));
    }
    for (const c of p.categories || []) {
      tags.append(element('span', c, 'badge' + (c === 'AI 应用' ? ' ai' : c === '效率工具' ? ' eff' : '')));
    }
    tags.append(element('span', `${p.language || '未标注语言'} · ★ ${Number(p.stars_total || 0).toLocaleString()}`, 'badge'));
    if (Number(p.days_on_trending || 0) >= 2) {
      tags.append(element('span', `本周上榜 ${Number(p.days_on_trending)} 天`, 'badge'));
    }
    card.append(tags, element('p', p.zh_tagline, 'tagline'), element('p', p.zh_summary, 'summary'));

    if (p.source === 'github_search_fallback') {
      card.append(element('p', '补充来源：近 14 天高增速新建项目。', 'muted'));
    }

    const highlights = Array.isArray(p.highlights) ? p.highlights : [];
    if (isWeeklyCard && highlights.length) {
      const box = element('div', undefined, 'highlights-box');
      box.append(element('p', '核心亮点', 'highlights-title'));
      const list = element('ul');
      for (const h of highlights) list.append(element('li', h));
      box.append(list);
      card.append(box);
      card.append(element('p', `适合人群：${p.suitable_for || '关注开源项目的读者'}`, 'suitable-line'));

      const details = element('details');
      details.append(element('summary', '查看英文原文简介与项目主题'));
      details.append(element('p', `原文简介：${p.description_raw || '暂无简介'}`));
      if ((p.topics || []).length) {
        details.append(element('p', `项目主题：${p.topics.slice(0, 8).join(' / ')}`));
      }
      card.append(details);
    } else {
      const details = element('details');
      details.append(element('summary', '展开亮点与原文'));
      const list = element('ul');
      for (const h of highlights) list.append(element('li', h));
      details.append(
        list,
        element('p', `适用人群：${p.suitable_for || '关注开源项目的读者'}`),
        element('p', `原文简介：${p.description_raw || '暂无简介'}`)
      );
      details.addEventListener('toggle', () => {
        card.classList.toggle('expanded', details.open);
      });
      card.append(details);
    }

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
    const isWeekly = data && data.edition === 'weekly';
    const items = isWeekly
      ? (Array.isArray(data.skipped_saturated) ? data.skipped_saturated : [])
      : (data && Array.isArray(data.repeating_hot) ? data.repeating_hot : []);
    bar.hidden = tab === 'favorites' || !items.length;
    bar.replaceChildren();
    if (bar.hidden) {
      bar.open = false;
      return;
    }

    if (isWeekly) {
      bar.append(element('summary', `本周休整（${items.length} 个重磅项目已连续推荐，本周自动让位给新项目）· 展开查看`));
    } else {
      const days = Number((data.stats || {}).cooldown_days || 0);
      bar.append(element('summary', `仍在霸榜（${items.length} 个熟面孔近 ${days} 天已推荐，今日已自动让位）· 展开查看`));
    }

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
      const streakLabel = isWeekly
        ? `已连推 ${Number(p.streak_weeks || 2)} 周`
        : `连霸第 ${Number(p.streak_days || 2)} 天`;
      const growthLabel = isWeekly
        ? `+${Number(p.stars_week || 0).toLocaleString()} 本周 Star`
        : `+${Number(p.stars_today || 0).toLocaleString()} 今日 Star`;
      row.append(name, element('span', streakLabel, 'badge'), element('span', growthLabel, 'repeating-growth'));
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
      [
        p.full_name,
        p.language,
        ...(p.categories || []),
        ...(p.topics || []),
        ...(p.highlights || []),
        p.zh_tagline,
        p.zh_summary,
      ]
        .join(' ')
        .toLowerCase()
        .includes(query)
    );
    $('cards').replaceChildren(...items.map(renderCard));
    $('status').textContent = items.length
      ? ''
      : tab === 'favorites'
        ? '还没有匹配的收藏。点项目卡片上的“收藏”，即可保留项目。'
        : '当前没有匹配项目，试试其他关键词或切换期次。';

    const list = currentArchive();
    const key = edition === 'weekly' ? 'week' : 'date';
    const position = list.findIndex(r => r[key] === $('date').value);
    $('previous').disabled = position < 0 || position >= list.length - 1;
    $('next').disabled = position <= 0;
  }

  async function getJson(path) {
    const response = await fetch(path, { cache: 'no-cache' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function syncEditionUI() {
    document.querySelectorAll('[data-edition]').forEach(btn => {
      btn.setAttribute('aria-pressed', String(btn.dataset.edition === edition));
    });
    $('tab-overall').textContent = edition === 'weekly' ? '本周精选 Top 5' : '当日新面孔 Top 5';

    const list = currentArchive();
    $('date').replaceChildren();
    for (const row of list) {
      const value = edition === 'weekly' ? row.week : row.date;
      const label = edition === 'weekly' ? `${row.week} (${row.date_range || row.date})` : row.date;
      const option = element('option', label);
      option.value = value;
      $('date').append(option);
    }
  }

  async function loadPeriod() {
    const version = ++requestVersion;
    $('status').textContent = edition === 'weekly' ? '正在加载每周精选…' : '正在加载日榜归档…';
    $('cards').replaceChildren();
    $('repeating').hidden = true;
    $('repeating').open = false;
    try {
      const list = currentArchive();
      const key = edition === 'weekly' ? 'week' : 'date';
      const row = list.find(r => r[key] === $('date').value);
      const pattern = edition === 'weekly' ? /^weekly\/\d{4}-W\d{2}\.json$/ : /^daily\/\d{4}-\d{2}-\d{2}\.json$/;
      if (!row || !pattern.test(row.file)) throw new Error('无效归档路径');
      const result = await getJson('data/' + row.file);
      if (version !== requestVersion) return;
      data = result;

      if (edition === 'weekly') {
        const stats = data.stats || {};
        const parts = [
          `${data.week} (${data.date_range || data.date})`,
          `严选自 ${stats.weekly_pool_size || 0} 个周度候选`,
        ];
        if (stats.return_count > 0) parts.push(`含 ${stats.return_count} 个持续火爆返场`);
        if (data.summary_mode === 'github_models' || data.summary_mode === 'llm') parts.push('AI 深度通读 README 编辑');
        $('meta').textContent = parts.join(' · ');
      } else {
        const stats = data.stats || {};
        let text = `${data.date} · ${stats.trending_pool_size || 0} 个候选 · ${
          data.source === 'github_search_fallback' ? 'GitHub Search 兜底榜（今日增星未知）' : 'GitHub Trending 日榜'
        } · 中文速读供选型参考`;
        if (stats.filtered_recent_count > 0) text += ` · 已过滤 ${stats.filtered_recent_count} 个近期熟面孔`;
        $('meta').textContent = text;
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
      : '暂时无法读取榜单。首次使用请先运行采集：python scripts/run_daily.py --mode weekly --no-push；也可稍后刷新重试。';
  }

  document.querySelectorAll('[data-edition]').forEach(button => {
    button.addEventListener('click', () => {
      const nextEdition = button.dataset.edition;
      if (nextEdition === edition) return;
      if (nextEdition === 'weekly' && !weeklyArchive.length) {
        $('status').textContent = '暂未生成周报归档，已停留在历史日榜。';
        return;
      }
      if (nextEdition === 'daily' && !dailyArchive.length) {
        $('status').textContent = '暂无历史日榜归档。';
        return;
      }
      edition = nextEdition;
      syncEditionUI();
      loadPeriod();
    });
  });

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
  $('date').addEventListener('change', loadPeriod);

  for (const [id, direction] of [['previous', 1], ['next', -1]]) {
    $(id).addEventListener('click', () => {
      const list = currentArchive();
      const key = edition === 'weekly' ? 'week' : 'date';
      const nextIndex = list.findIndex(r => r[key] === $('date').value) + direction;
      if (list[nextIndex]) {
        $('date').value = list[nextIndex][key];
        loadPeriod();
      }
    });
  }

  async function init() {
    if (location.protocol === 'file:') {
      showError();
      return;
    }
    try {
      const [weeklyRes, dailyRes] = await Promise.allSettled([
        getJson('data/weekly/index.json'),
        getJson('data/index.json'),
      ]);
      weeklyArchive = weeklyRes.status === 'fulfilled' && Array.isArray(weeklyRes.value.weeks) ? weeklyRes.value.weeks : [];
      dailyArchive = dailyRes.status === 'fulfilled' && Array.isArray(dailyRes.value.dates) ? dailyRes.value.dates : [];
      if (!weeklyArchive.length && !dailyArchive.length) throw new Error('empty');
      edition = weeklyArchive.length ? 'weekly' : 'daily';
      syncEditionUI();
      await loadPeriod();
    } catch {
      showError();
    }
  }

  init();
})();
