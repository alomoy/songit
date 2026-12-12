// admin.html. The database functions in supabase/admin.sql enforce every
// permission; hiding tabs here is only for tidiness.
(function () {
  const $ = id => document.getElementById(id);
  const bn = n => String(n).replace(/\d/g, d => '০১২৩৪৫৬৭৮৯'[d]);
  const day = value => value ? new Date(value).toLocaleDateString('en-CA') : '—';
  let access = null;
  let songs = null; // id -> "name — artist"
  let users = [];
  let stats = null;
  let userSort = { key: 'joined', dir: -1 };
  let songSort = { key: 'favorites', dir: -1 };

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function fail(error) {
    console.error(error.message);
    $('admin-message').textContent = 'সমস্যা: ' + error.message;
  }

  async function rpc(name, args) {
    const { data, error } = await sb.rpc(name, args);
    if (error) { fail(error); return null; }
    $('admin-message').textContent = '';
    return data === null ? true : data;
  }

  async function songNames() {
    if (songs) return songs;
    const page = await fetch('all-songs.html').then(r => r.text());
    const source = new DOMParser().parseFromString(page, 'text/html');
    songs = new Map(Array.from(source.querySelectorAll('#song-list li[data-id]'), li =>
      [li.dataset.id, li.dataset.artist ? `${li.dataset.name} — ${li.dataset.artist}` : li.dataset.name]));
    return songs;
  }
  const songName = id => songs.get(id) || `(মুছে ফেলা গান ${id})`;

  // columns: [key, heading, formatter]; clicking a heading sorts by it.
  function table(columns, data, sort, redraw, onRow) {
    const t = el('table');
    const head = t.createTHead().insertRow();
    columns.forEach(([key, label]) => {
      const th = el('th');
      const btn = el('button', label + (sort.key === key ? (sort.dir > 0 ? ' ▲' : ' ▼') : ''));
      btn.type = 'button';
      btn.addEventListener('click', () => {
        sort.dir = sort.key === key ? -sort.dir : ['name', 'email'].includes(key) ? 1 : -1;
        sort.key = key;
        redraw();
      });
      th.appendChild(btn);
      head.appendChild(th);
    });
    const body = t.createTBody();
    const compare = (a, b) => typeof a === 'number' ? a - b : String(a || '').localeCompare(String(b || ''));
    data.slice().sort((a, b) => compare(a[sort.key], b[sort.key]) * sort.dir).forEach(item => {
      const row = body.insertRow();
      columns.forEach(([key, , format]) => row.appendChild(el('td', format ? format(item[key]) : item[key])));
      if (onRow) {
        row.className = 'clickable';
        row.tabIndex = 0;
        row.addEventListener('click', () => onRow(item));
        row.addEventListener('keydown', e => { if (e.key === 'Enter') onRow(item); });
      }
    });
    return t;
  }

  function drawUsers() {
    const q = $('user-filter').value.trim().toLowerCase();
    const shown = users.filter(u => !q || `${u.name} ${u.email}`.toLowerCase().includes(q));
    $('user-count').textContent = `${bn(shown.length)} / ${bn(users.length)} অ্যাকাউন্ট`;
    $('user-table').replaceChildren(table([
      ['name', 'নাম'], ['email', 'ইমেইল'], ['joined', 'যোগদান', day], ['last_seen', 'শেষ লগইন', day],
      ['favorites', 'প্রিয়', bn], ['playlists', 'প্লেলিস্ট', bn], ['plays', 'শোনা', bn],
    ], shown, userSort, drawUsers, showUser));
  }

  function songList(title, ids) {
    const box = el('div');
    box.appendChild(el('h3', `${title} (${bn(ids.length)})`));
    const list = el('ol');
    ids.forEach(id => list.appendChild(el('li', songName(id))));
    box.appendChild(ids.length ? list : el('p', 'নেই'));
    return box;
  }

  async function showUser(user) {
    const [data] = await Promise.all([rpc('admin_user_lists', { target: user.id }), songNames()]);
    if (!data) return;
    $('user-detail').replaceChildren(
      el('h2', user.name || user.email),
      songList('প্রিয় গান', data.favorites),
      ...data.playlists.map(p => songList('প্লেলিস্ট: ' + p.name, p.songs)));
    $('user-detail').scrollIntoView({ behavior: 'smooth' });
  }

  function drawStats() {
    const totals = stats.totals;
    $('stat-cards').replaceChildren(...[
      ['অ্যাকাউন্ট', totals.users], ['প্রিয়', totals.favorites],
      ['প্লেলিস্ট', totals.playlists], ['মোট শোনা', totals.plays],
    ].map(([label, value]) => {
      const card = el('div', undefined, 'admin-card');
      card.append(el('strong', bn(value)), el('span', label));
      return card;
    }));
    const data = stats.songs.map(s => Object.assign({ name: songName(s.song_id) }, s));
    const top = key => data.filter(s => s[key] > 0).sort((a, b) => b[key] - a[key])[0];
    const fav = top('favorites');
    const played = top('plays');
    $('stat-summary').replaceChildren(
      el('p', fav ? `সবচেয়ে প্রিয় গান: ${fav.name} (${bn(fav.favorites)} জন)` : 'এখনও কেউ প্রিয় তালিকায় গান রাখেনি।'),
      el('p', played ? `সবচেয়ে বেশি শোনা: ${played.name} (${bn(played.plays)} বার)` : 'এখনও কোনো গান শোনা হয়নি।'));
    $('song-table').replaceChildren(table([
      ['name', 'গান'], ['favorites', 'প্রিয়', bn], ['plays', 'শোনা', bn],
      ['listeners', 'শ্রোতা', bn], ['in_playlists', 'প্লেলিস্টে', bn],
    ], data, songSort, drawStats));
  }

  const PERMS = [['can_users', 'অ্যাকাউন্ট'], ['can_stats', 'পরিসংখ্যান'], ['can_admins', 'অ্যাডমিন']];

  async function drawAdmins() {
    const list = await rpc('admin_list');
    if (!list) return;
    $('admin-list').replaceChildren(...list.map(admin => {
      const row = el('li');
      const perms = admin.is_owner ? 'মালিক' : PERMS.filter(([k]) => admin[k]).map(p => p[1]).join(', ');
      row.appendChild(el('span', `${admin.email} — ${perms}`));
      if (!admin.is_owner) {
        const edit = el('button', 'পরিবর্তন');
        edit.type = 'button';
        edit.addEventListener('click', () => {
          $('admin-email').value = admin.email;
          PERMS.forEach(([k]) => { $(k).checked = admin[k]; });
        });
        const remove = el('button', 'বাদ দিন');
        remove.type = 'button';
        remove.addEventListener('click', async () => {
          if (!confirm(`${admin.email} কে অ্যাডমিন থেকে বাদ দেবেন?`)) return;
          if (await rpc('admin_set', { target: admin.email, users: false, stats: false, admins: false })) drawAdmins();
        });
        row.append(edit, remove);
      }
      return row;
    }));
  }

  async function open(tab) {
    document.querySelectorAll('#admin-tabs button')
      .forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
    ['users', 'stats', 'admins'].forEach(name => { $('panel-' + name).hidden = name !== tab; });
    if (tab === 'users') {
      const data = await rpc('admin_users');
      if (data) { users = data; drawUsers(); }
    } else if (tab === 'stats') {
      const [data] = await Promise.all([rpc('admin_song_stats'), songNames()]);
      if (data) { stats = data; drawStats(); }
    } else {
      drawAdmins();
    }
  }

  document.querySelectorAll('#admin-tabs button')
    .forEach(b => b.addEventListener('click', () => open(b.dataset.tab)));
  $('user-filter').addEventListener('input', drawUsers);

  $('admin-form').addEventListener('submit', async e => {
    e.preventDefault();
    const args = {
      target: $('admin-email').value,
      users: $('can_users').checked, stats: $('can_stats').checked, admins: $('can_admins').checked,
    };
    if (!(args.users || args.stats || args.admins)) {
      $('admin-message').textContent = 'অন্তত একটি অনুমতি বেছে নিন।';
      return;
    }
    if (await rpc('admin_set', args)) { e.target.reset(); drawAdmins(); }
  });

  // library.js looks up the caller's access and announces it.
  function showAccess(value) {
    access = value;
    const allowed = access ? PERMS.filter(([k]) => access[k]).map(([k]) => k.slice(4)) : [];
    $('admin-denied').hidden = allowed.length > 0;
    $('admin-app').hidden = !allowed.length;
    if (!allowed.length) {
      ['user-table', 'user-detail', 'stat-cards', 'stat-summary', 'song-table', 'admin-list']
        .forEach(id => $(id).replaceChildren());
      return;
    }
    document.querySelectorAll('#admin-tabs button')
      .forEach(b => { b.hidden = !allowed.includes(b.dataset.tab); });
    PERMS.forEach(([k]) => { $(k).disabled = !access[k]; });
    open(allowed[0]);
  }

  document.addEventListener('admin:access', e => showAccess(e.detail));
  if (window.adminAccess !== undefined) showAccess(window.adminAccess);
})();

function toggleMenu() {
  document.querySelector('.topnav .menu').classList.toggle('show');
}
