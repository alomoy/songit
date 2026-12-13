// popular.html and recent.html: songs ranked across all users. The rows are
// taken from all-songs.html so they don't have to be baked in a third time.
(function () {
  const $ = id => document.getElementById(id);
  const listEl = $('song-list');
  const emptyRow = $('no-match-row');
  const mode = document.body.querySelector('[data-chart]').dataset.chart;
  const bn = n => String(n).replace(/\d/g, d => '০১২৩৪৫৬৭৮৯'[d]);
  let rows = [];
  let stats = [];
  let order = 'favorites';
  let visible = [];
  let playerLoaded = false;

  const toTrack = li => ({
    id: li.dataset.id, name: li.dataset.name, artist: li.dataset.artist,
    album: li.dataset.album, image: li.dataset.image, path: li.dataset.path,
  });

  function badge(row, stat) {
    if (mode === 'recent') {
      return new Date(stat.played_at).toLocaleString('bn-BD', { dateStyle: 'medium', timeStyle: 'short' });
    }
    return `♥ ${bn(stat.favorites)} · ▶ ${bn(stat.plays)}`;
  }

  function render() {
    const q = $('search-input').value.trim().toLowerCase();
    const ranked = mode === 'popular'
      ? stats.filter(s => s[order] > 0).sort((a, b) => b[order] - a[order])
      : stats;
    const filters = ['album', 'singer', 'group', 'genre', 'subgenre']
      .map(key => [key, $(key + 'Select') ? $(key + 'Select').value : ''])
      .filter(([, value]) => value);
    const from = $('dateFrom') ? $('dateFrom').value : '';
    const to = $('dateTo') ? $('dateTo').value : '';
    const byId = new Map(rows.map(li => [li.dataset.id, li]));
    rows.forEach(li => { li.style.display = 'none'; });
    visible = [];
    ranked.forEach(stat => {
      const li = byId.get(stat.song_id);
      if (!li || (q && !li.dataset.search.includes(q))) return;
      if (!filters.every(([key, value]) => li.dataset[key] === value)) return;
      if (from || to) {
        const day = new Date(stat.played_at).toLocaleDateString('en-CA'); // YYYY-MM-DD
        if ((from && day < from) || (to && day > to)) return;
      }
      let tag = li.querySelector('.song-stat');
      if (!tag) {
        tag = document.createElement('span');
        tag.className = 'song-stat';
        li.querySelector('.song-info').appendChild(tag);
      }
      tag.textContent = badge(li, stat);
      li.style.display = '';
      listEl.insertBefore(li, emptyRow);
      visible.push(li);
    });
    $('count-line').textContent = `${bn(visible.length)}টি গান`;
    emptyRow.style.display = visible.length ? 'none' : '';
    emptyRow.textContent = q || filters.length || from || to ? 'কোনো গান পাওয়া যায়নি।' : 'এখনও কোনো তথ্য নেই।';
    pageRows(visible, JSON.stringify([order, q, filters, from, to]));
  }

  function play(li) {
    const list = visible.slice();
    const index = list.indexOf(li);
    if (index === -1) return;
    rows.forEach(r => r.classList.remove('active'));
    li.classList.add('active');
    window.track_list = list.map(toTrack);
    const start = () => { track_index = index; loadTrack(index); playTrack(); };
    if (playerLoaded) return start();
    playerLoaded = true;
    $('player-root').hidden = false;
    const script = document.createElement('script');
    script.src = 'players/main.js';
    script.onload = () => {
      ['play', 'pause', 'ended'].forEach(e => curr_track.addEventListener(e, syncPlayIcon));
      start();
    };
    document.body.appendChild(script);
  }

  async function init() {
    $('player-root').hidden = true;
    try {
      if (!window.sb) throw new Error('Supabase did not load');
      const [page, result] = await Promise.all([
        fetch('all-songs.html').then(r => r.text()),
        sb.rpc(mode === 'popular' ? 'popular_songs' : 'recent_songs'),
      ]);
      if (result.error) throw result.error;
      stats = result.data;
      const wanted = new Set(stats.map(s => s.song_id));
      const source = new DOMParser().parseFromString(page, 'text/html');
      rows = Array.from(source.querySelectorAll('#song-list li[data-id]'))
        .filter(li => wanted.has(li.dataset.id))
        .map(li => document.importNode(li, true));
      rows.forEach(li => {
        li.style.display = 'none';
        li.querySelectorAll('[onclick]').forEach(a => a.setAttribute('onclick', 'event.stopPropagation()'));
        li.addEventListener('click', () => play(li));
        listEl.insertBefore(li, emptyRow);
      });
      render(); // library.js adds the row buttons when the rows appear
    } catch (error) {
      console.error(error.message);
      emptyRow.style.display = '';
      emptyRow.textContent = 'তথ্য আনা গেল না। পরে আবার চেষ্টা করুন।';
    }
    $('list-loading').classList.add('hidden');
    $('song-list-wrap').classList.add('ready');
  }

  $('search-input').addEventListener('input', render);
  ['albumSelect', 'singerSelect', 'groupSelect', 'genreSelect', 'subgenreSelect', 'dateFrom', 'dateTo']
    .forEach(id => $(id) && $(id).addEventListener('change', render));
  if ($('filter-toggle')) $('filter-toggle').addEventListener('click', () => {
    const open = $('filter-panel').classList.toggle('open');
    $('filter-toggle').classList.toggle('open', open);
    $('filter-toggle').setAttribute('aria-expanded', String(open));
  });
  document.querySelectorAll('[data-order]').forEach(btn => btn.addEventListener('click', () => {
    order = btn.dataset.order;
    document.querySelectorAll('[data-order]').forEach(b => b.classList.toggle('on', b === btn));
    render();
  }));
  init();
})();

function syncPlayIcon() {
  document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
  const icon = document.querySelector('#song-list li.active .song-play i');
  if (icon && typeof curr_track !== 'undefined' && !curr_track.paused) icon.className = 'fa fa-pause';
}

function markWrappedRows() {
    // Measure every row before changing any: alternating the two makes the
    // browser lay the whole list out again for each row.
    const infos = Array.from(document.querySelectorAll('#song-list .song-info'));
    const wrapped = infos.map(info => {
        const children = Array.from(info.children);
        return children.some(el => el.offsetHeight &&
            el.offsetTop >= children[0].offsetTop + children[0].offsetHeight);
    });
    infos.forEach((info, i) => info.classList.toggle('wrapped', wrapped[i]));
}

function toggleMenu() {
  document.querySelector('.topnav .menu').classList.toggle('show');
}
