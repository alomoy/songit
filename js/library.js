// Signed-in features on every song list: favorite and playlist buttons on each
// row, plus recording what was played. account.js builds on window.library.
(function () {
  if (!window.sb) return;

  const favorites = new Set();
  let playlists = []; // [{ id, name, songs: [song_id, ...] }]
  let loadedFor = null;
  let lastLogged = null;

  const changed = () => document.dispatchEvent(new CustomEvent('library:change'));

  // Returns data, or null after telling the user something went wrong.
  async function run(query) {
    const { data, error } = await query;
    if (error) {
      console.error(error.message);
      toast('সমস্যা হয়েছে, আবার চেষ্টা করুন');
      return null;
    }
    return data || true;
  }

  async function checkAdmin() {
    let access = null;
    if (sbUser) {
      const { data, error } = await sb.rpc('my_admin_access');
      if (error) console.error(error.message); // e.g. admin.sql not run yet
      access = data || null;
    }
    const link = document.getElementById('admin-link');
    if (link) link.hidden = !access;
    window.adminAccess = access;
    document.dispatchEvent(new CustomEvent('admin:access', { detail: access }));
  }

  async function load() {
    const uid = sbUser ? sbUser.id : null;
    if (uid === loadedFor) return;
    loadedFor = uid;
    favorites.clear();
    playlists = [];
    if (uid) {
      const [favs, lists] = await Promise.all([
        run(sb.from('favorites').select('song_id').order('created_at', { ascending: false })),
        run(sb.from('playlists').select('id,name,playlist_songs(song_id,added_at)').order('created_at')),
      ]);
      (favs || []).forEach(f => favorites.add(f.song_id));
      playlists = (lists || []).map(p => ({
        id: p.id,
        name: p.name,
        songs: p.playlist_songs
          .sort((a, b) => a.added_at.localeCompare(b.added_at))
          .map(s => s.song_id),
      }));
    }
    paint();
    changed();
  }

  async function toggleFavorite(id) {
    if (!sbUser) return sbSignIn();
    const had = favorites.has(id);
    const ok = await run(had
      ? sb.from('favorites').delete().eq('song_id', id)
      : sb.from('favorites').insert({ song_id: id }));
    if (!ok) return;
    had ? favorites.delete(id) : favorites.add(id);
    paint();
    changed();
  }

  async function setInPlaylist(list, songId, wanted) {
    const ok = await run(wanted
      ? sb.from('playlist_songs').upsert({ playlist_id: list.id, song_id: songId })
      : sb.from('playlist_songs').delete().eq('playlist_id', list.id).eq('song_id', songId));
    if (!ok) return false;
    list.songs = list.songs.filter(s => s !== songId);
    if (wanted) list.songs.push(songId);
    changed();
    return true;
  }

  async function createPlaylist(name) {
    const rows = await run(sb.from('playlists').insert({ name }).select('id,name'));
    if (!rows) return null;
    const list = { id: rows[0].id, name: rows[0].name, songs: [] };
    playlists.push(list);
    changed();
    return list;
  }

  async function deletePlaylist(id) {
    if (!(await run(sb.from('playlists').delete().eq('id', id)))) return;
    playlists = playlists.filter(p => p.id !== id);
    changed();
  }

  // ---- UI ----------------------------------------------------------------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function toast(message) {
    const node = el('div', 'lib-toast', message);
    document.body.appendChild(node);
    setTimeout(() => node.remove(), 2500);
  }

  function openPlaylistDialog(songId, songName) {
    if (!sbUser) return sbSignIn();
    const backdrop = el('div', 'lib-backdrop');
    const box = el('div', 'lib-dialog');
    box.appendChild(el('h3', '', 'প্লেলিস্টে যোগ করুন'));
    box.appendChild(el('p', 'lib-song', songName));
    const listBox = el('div', 'lib-lists');
    box.appendChild(listBox);

    function addCheckbox(list) {
      const label = el('label');
      const check = el('input');
      check.type = 'checkbox';
      check.checked = list.songs.includes(songId);
      check.addEventListener('change', async () => {
        if (!(await setInPlaylist(list, songId, check.checked))) check.checked = !check.checked;
      });
      label.append(check, el('span', '', list.name));
      listBox.appendChild(label);
    }
    playlists.forEach(addCheckbox);

    const form = el('form');
    const input = el('input');
    input.placeholder = 'নতুন প্লেলিস্টের নাম';
    input.maxLength = 80;
    input.required = true;
    form.append(input, el('button', '', 'তৈরি করুন'));
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const name = input.value.trim();
      if (!name) return;
      const list = await createPlaylist(name);
      if (!list) return;
      await setInPlaylist(list, songId, true);
      addCheckbox(list);
      input.value = '';
    });

    const close = el('button', 'lib-close', 'বন্ধ করুন');
    close.type = 'button';
    close.addEventListener('click', () => backdrop.remove());
    backdrop.addEventListener('click', e => { if (e.target === backdrop) backdrop.remove(); });

    box.append(form, close);
    backdrop.appendChild(box);
    document.body.appendChild(backdrop);
  }

  function rowButton(className, icon, label, onClick) {
    const btn = el('button', className);
    btn.type = 'button';
    btn.title = label;
    btn.setAttribute('aria-label', label);
    btn.appendChild(el('i', icon));
    btn.addEventListener('click', e => { e.stopPropagation(); onClick(); });
    return btn;
  }

  // The track the player is on, once players/main.js has loaded.
  function currentTrack() {
    if (typeof track_list === 'undefined' || typeof track_index === 'undefined') {
      return window.miniTrack ? window.miniTrack() : null; // js/persist.js
    }
    return track_list[track_index];
  }

  function paintPlayer() {
    const btn = document.getElementById('player-fav');
    if (!btn) return;
    const track = currentTrack();
    const on = !!track && favorites.has(track.id);
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', String(on));
  }

  function paint() {
    paintPlayer();
    document.querySelectorAll('#song-list li[data-id]').forEach(li => {
      const actions = li.querySelector('.song-actions');
      let fav = actions.querySelector('.song-fav');
      if (!fav) {
        fav = rowButton('song-fav', 'fa fa-heart', 'প্রিয় তালিকা', () => toggleFavorite(li.dataset.id));
        actions.prepend(
          fav,
          rowButton('song-add', 'fa fa-plus', 'প্লেলিস্টে যোগ করুন',
            () => openPlaylistDialog(li.dataset.id, li.dataset.name))
        );
      }
      const on = favorites.has(li.dataset.id);
      fav.classList.toggle('on', on);
      fav.setAttribute('aria-pressed', String(on));
    });
    if (typeof markWrappedRows === 'function') markWrappedRows();
  }

  // Signed-out listeners: count a song once a day in this browser. Nothing
  // about the listener is sent (supabase/admin.sql).
  const counting = new Set();
  async function countAnonymousPlay(id) {
    const day = new Date().toLocaleDateString('en-CA');
    const read = () => {
      try {
        const saved = JSON.parse(localStorage.getItem('songit-counted'));
        return saved && saved.day === day ? saved.ids : [];
      } catch (e) { return []; }
    };
    if (counting.has(id) || read().includes(id)) return;
    counting.add(id);
    const { error } = await sb.rpc('log_play', { song: id });
    counting.delete(id);
    if (error) return console.error(error.message); // e.g. admin.sql not run yet
    try {
      localStorage.setItem('songit-counted', JSON.stringify({ day, ids: [...read(), id] }));
    } catch (e) { /* storage blocked: the play still counted */ }
  }

  // Media events don't bubble, so listen in the capture phase; this catches
  // the <audio> element players/main.js creates later.
  document.addEventListener('loadstart', paintPlayer, true); // track changed
  document.addEventListener('playing', () => {
    const track = currentTrack();
    if (!track || !track.id) return;
    if (track.id === window.resumedId) { // carried over from the previous page
      window.resumedId = null;
      lastLogged = track.id;
      return;
    }
    if (!sbUser) return countAnonymousPlay(track.id);
    if (track.id === lastLogged) return;
    lastLogged = track.id;
    sb.from('recent_plays')
      .upsert({ user_id: sbUser.id, song_id: track.id, played_at: new Date().toISOString() })
      .then(({ error }) => { if (error) console.error(error.message); });
  }, true);

  window.library = {
    favorites,
    playlists: () => playlists,
    setInPlaylist,
    deletePlaylist,
    toast,
    run,
    ready: () => sbUser && loadedFor === sbUser.id,
  };

  document.addEventListener('auth:change', load);
  document.addEventListener('auth:change', checkAdmin);
  if (window.sbUser) { load(); checkAdmin(); } // signed in before we listened
  document.addEventListener('DOMContentLoaded', () => {
    const playerFav = document.getElementById('player-fav');
    if (playerFav) playerFav.addEventListener('click', () => {
      const track = currentTrack();
      if (track) toggleFavorite(track.id);
    });
    const list = document.getElementById('song-list');
    if (!list) return;
    paint();
    // index.html adds its rows after fetching songs.csv.
    new MutationObserver(paint).observe(list, { childList: true });
  });
})();
