// account.html: every song is already in the page (hidden); each tab shows the
// user's subset of those rows, in order, and feeds them to the shared player.
(function () {
  const $ = id => document.getElementById(id);
  const listEl = $('song-list');
  const emptyRow = $('no-match-row');
  const rows = Array.from(listEl.querySelectorAll('li[data-id]'));
  const byId = new Map(rows.map(li => [li.dataset.id, li]));
  let tab = 'recent';
  let recentIds = [];
  let visible = [];
  let playerLoaded = false;

  const bn = n => String(n).replace(/\d/g, d => '০১২৩৪৫৬৭৮৯'[d]);
  const toTrack = li => ({
    id: li.dataset.id, name: li.dataset.name, artist: li.dataset.artist,
    album: li.dataset.album, image: li.dataset.image, path: li.dataset.path,
  });

  function currentPlaylist() {
    return window.library && library.playlists().find(p => p.id === $('playlistSelect').value);
  }

  function idsForTab() {
    if (!window.library || !window.sbUser) return [];
    if (tab === 'recent') return recentIds;
    if (tab === 'favorites') return Array.from(library.favorites);
    const list = currentPlaylist();
    return list ? list.songs : [];
  }

  function syncPlaylistSelect() {
    const select = $('playlistSelect');
    const chosen = select.value;
    select.textContent = '';
    (window.library ? library.playlists() : []).forEach(p => {
      select.add(new Option(`${p.name} (${bn(p.songs.length)})`, p.id));
    });
    if (Array.from(select.options).some(o => o.value === chosen)) select.value = chosen;
  }

  function render() {
    const signedIn = !!window.sbUser;
    syncPlaylistSelect();
    $('signin-box').hidden = signedIn;
    $('account-tabs').hidden = !signedIn;
    $('list-controls').hidden = !signedIn || tab === 'feedback';
    $('playlist-bar').hidden = !signedIn || tab !== 'playlists' || !currentPlaylist();
    $('feedback-form').hidden = !signedIn || tab !== 'feedback';
    $('song-list-wrap').hidden = !signedIn || tab === 'feedback';

    const q = $('search-input').value.trim().toLowerCase();
    const filters = ['album', 'singer', 'group', 'genre', 'subgenre']
      .map(key => [key, $(key + 'Select').value])
      .filter(([, value]) => value);
    const inTab = idsForTab().map(id => byId.get(id)).filter(Boolean);
    visible = inTab.filter(li =>
      filters.every(([key, value]) => li.dataset[key] === value) &&
      (!q || li.dataset.search.includes(q)));

    rows.forEach(li => { li.style.display = 'none'; });
    visible.forEach(li => {
      li.style.display = '';
      listEl.insertBefore(li, emptyRow);
    });

    $('count-line').textContent = signedIn && tab !== 'feedback' ? `${bn(visible.length)}টি গান` : '';
    emptyRow.style.display = visible.length ? 'none' : '';
    emptyRow.textContent = inTab.length ? 'কোনো গান পাওয়া যায়নি।' : {
      recent: 'এখনও কোনো গান শোনা হয়নি।',
      favorites: 'গানের ♥ চিহ্নে চাপ দিয়ে প্রিয় তালিকায় রাখুন।',
      playlists: currentPlaylist() ? 'এই প্লেলিস্টে কোনো গান নেই।' : 'গানের + চিহ্নে চাপ দিয়ে প্লেলিস্ট তৈরি করুন।',
    }[tab] || '';
    markRows();
  }

  function markRows() {
    if (typeof markWrappedRows === 'function') markWrappedRows();
  }

  function play(li) {
    const list = visible.slice();
    const index = list.indexOf(li);
    if (index === -1) return;
    rows.forEach(r => r.classList.remove('active'));
    li.classList.add('active');
    window.track_list = list.map(toTrack);

    if (!playerLoaded) {
      playerLoaded = true;
      $('player-root').hidden = false;
      const script = document.createElement('script');
      script.src = 'players/main.js';
      script.onload = () => {
        ['play', 'pause', 'ended'].forEach(e => curr_track.addEventListener(e, syncPlayIcon));
        track_index = index;
        loadTrack(index);
        playTrack();
      };
      document.body.appendChild(script);
    } else {
      track_index = index;
      loadTrack(index);
      playTrack();
    }
  }

  async function loadRecent() {
    recentIds = [];
    if (window.sbUser) {
      const data = await library.run(sb.from('recent_plays')
        .select('song_id').order('played_at', { ascending: false }).limit(100));
      recentIds = (data || []).map(r => r.song_id);
    }
    render();
  }

  rows.forEach(li => li.addEventListener('click', () => play(li)));
  $('search-input').addEventListener('input', render);
  ['albumSelect', 'singerSelect', 'groupSelect', 'genreSelect', 'subgenreSelect', 'playlistSelect']
    .forEach(id => $(id).addEventListener('change', render));

  $('filter-toggle').addEventListener('click', () => {
    const open = $('filter-panel').classList.toggle('open');
    $('filter-toggle').classList.toggle('open', open);
    $('filter-toggle').setAttribute('aria-expanded', String(open));
  });

  document.querySelectorAll('#account-tabs button').forEach(btn => {
    btn.addEventListener('click', () => {
      tab = btn.dataset.tab;
      document.querySelectorAll('#account-tabs button')
        .forEach(b => b.classList.toggle('on', b === btn));
      tab === 'recent' ? loadRecent() : render();
    });
  });

  $('signin-btn').addEventListener('click', () => window.sbSignIn && sbSignIn());

  $('playlist-delete').addEventListener('click', () => {
    const list = currentPlaylist();
    if (list && confirm(`"${list.name}" প্লেলিস্টটি মুছে ফেলবেন?`)) library.deletePlaylist(list.id);
  });

  $('feedback-form').addEventListener('submit', async e => {
    e.preventDefault();
    const message = $('feedback-text').value.trim();
    if (message.length < 3) return;
    const button = e.target.querySelector('button');
    button.disabled = true;
    if (await library.run(sb.from('feedback').insert({ message }))) {
      $('feedback-text').value = '';
      library.toast('ধন্যবাদ! আপনার মতামত পাঠানো হয়েছে।');
    }
    button.disabled = false;
  });

  document.addEventListener('library:change', render);
  document.addEventListener('auth:change', loadRecent);

  $('player-root').hidden = true; // until something is played
  $('list-loading').classList.add('hidden');
  $('song-list-wrap').classList.add('ready');
  loadRecent(); // sign-in may already be done, with its event long gone
})();

function syncPlayIcon() {
  document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
  const icon = document.querySelector('#song-list li.active .song-play i');
  if (icon && typeof curr_track !== 'undefined' && !curr_track.paused) icon.className = 'fa fa-pause';
}

function markWrappedRows() {
  document.querySelectorAll('#song-list .song-info').forEach(info => {
    const children = Array.from(info.children);
    const wraps = children.some(el => el.offsetTop > children[0].offsetTop + 4);
    info.classList.toggle('wrapped', wraps);
  });
}

function toggleMenu() {
  document.querySelector('.topnav .menu').classList.toggle('show');
}
