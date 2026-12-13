// Keeps the music going from page to page. The queue and position are saved
// while playing (for this tab only) and picked up by the next page: by the
// full player where the page loads one (players/main.js calls
// restorePlayback), otherwise by a small bar made here.
(function () {
  const QUEUE = 'songit-queue';
  const NOW = 'songit-now';

  function read() {
    try {
      const queue = JSON.parse(sessionStorage.getItem(QUEUE));
      const now = JSON.parse(sessionStorage.getItem(NOW));
      return queue && now && queue[now.index] ? Object.assign(now, { queue }) : null;
    } catch (e) { return null; }
  }

  const saved = read(); // what the previous page left
  let mini = null;      // the small bar, where there is no full player
  let started = false;  // nothing is saved until something has played here
  let writtenQueue = null;
  let lastWrite = 0;
  let pending = null;   // position still to be applied once the file loads
  let picked = false;   // a song on this page was chosen before the player loaded
  let leaving = false;
  let waiting = null;   // starts playback once the browser lets it

  // Library counting skips the song carried over: it was counted already.
  if (saved && saved.time > 0) window.resumedId = saved.queue[saved.index].id;

  function current() {
    if (mini) return { queue: mini.queue, index: mini.index, audio: mini.audio, shuffle: saved.shuffle, repeat: saved.repeat };
    if (typeof curr_track === 'undefined' || typeof track_list === 'undefined') return null;
    return { queue: track_list, index: track_index, audio: curr_track, shuffle: shuffle_mode, repeat: repeat_mode };
  }

  function save() {
    const state = started && !leaving && current();
    if (!state || !state.queue[state.index]) return;
    lastWrite = Date.now();
    try {
      if (state.queue !== writtenQueue) {
        // Player pages live one folder down, so keep full image addresses.
        sessionStorage.setItem(QUEUE, JSON.stringify(state.queue.map(t =>
          Object.assign({}, t, { image: t.image && new URL(t.image, location.href).href }))));
        writtenQueue = state.queue;
      }
      sessionStorage.setItem(NOW, JSON.stringify({
        index: state.index,
        time: pending !== null ? pending : state.audio.currentTime,
        playing: !state.audio.paused || waiting !== null,
        shuffle: state.shuffle,
        repeat: state.repeat,
      }));
    } catch (e) { /* storage blocked or full: playback just won't carry over */ }
  }

  function seekWhenReady(audio, time) {
    const src = audio.src;
    pending = time;
    audio.addEventListener('loadedmetadata', () => {
      if (audio.src === src) audio.currentTime = time;
      pending = null;
    }, { once: true });
  }

  // Some browsers won't start sound on a freshly loaded page. Then the next
  // click or key press anywhere carries on.
  function resume(audio, play) {
    audio.play().then(play).catch(error => {
      if (error.name !== 'NotAllowedError') return;
      const hint = document.createElement('button');
      hint.type = 'button';
      hint.id = 'resume-hint';
      hint.textContent = '▶ গান চালু রাখতে যেকোনো জায়গায় চাপ দিন';
      const stop = () => {
        waiting = null;
        hint.remove();
        document.removeEventListener('click', go, true);
        document.removeEventListener('keydown', go, true);
      };
      const go = event => {
        stop();
        // The players' own buttons and the song rows do their own playing.
        if (!event.target.closest('#player-root, #mini-player, #song-list li')) play();
      };
      waiting = stop;
      document.body.appendChild(hint);
      document.addEventListener('click', go, true);
      document.addEventListener('keydown', go, true);
    });
  }

  // Offers this page's own list while the earlier one is still playing.
  function offerThisList() {
    const list = document.getElementById('song-list');
    if (!list || document.getElementById('play-this-list')) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.id = 'play-this-list';
    button.textContent = '▶ এ সঙ্গীতগুলো শুনুন';
    button.addEventListener('click', () => {
      const first = Array.from(list.querySelectorAll('li[data-id]')).find(li => li.offsetParent);
      if (first) first.click();
    });
    list.before(button);
  }

  window.restorePlayback = function () {
    if (!saved || picked || mini) return;
    track_list = saved.queue;
    track_index = saved.index;
    shuffle_mode = saved.shuffle;
    repeat_mode = saved.repeat;
    updateShuffleUI();
    updateRepeatUI();
    loadTrack(track_index);
    seekWhenReady(curr_track, saved.time);
    started = true;
    if (saved.playing) resume(curr_track, playTrack);
    const id = saved.queue[saved.index].id;
    document.querySelectorAll('#song-list li[data-id]').forEach(li => li.classList.toggle('active', li.dataset.id === id));
    offerThisList();
  };

  // ---- the small bar ------------------------------------------------------

  function makeButton(icon, label, onClick) {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('aria-label', label);
    button.title = label;
    button.innerHTML = `<i class="fa ${icon}"></i>`;
    button.addEventListener('click', onClick);
    return button;
  }

  function removeMini() {
    if (!mini) return;
    const { audio, bar } = mini;
    mini = null;
    audio.pause();
    audio.remove();
    bar.remove();
    document.body.classList.remove('has-mini-player');
  }

  function startMini() {
    const audio = document.createElement('audio');
    const bar = document.createElement('div');
    bar.id = 'mini-player';
    const title = document.createElement('a');
    const seek = document.createElement('input');
    seek.type = 'range';
    seek.max = 1000;
    seek.value = 0;
    seek.setAttribute('aria-label', 'গানের অবস্থান');

    const play = () => audio.play().catch(() => {}); // blocked: the button stays on "play"
    function load(index) {
      mini.index = (index + mini.queue.length) % mini.queue.length;
      const track = mini.queue[mini.index];
      audio.src = track.path;
      title.textContent = `${track.name} · ${track.artist}`;
      title.href = `all-songs.html?query=${encodeURIComponent(track.name)}`;
      seek.value = 0;
    }
    const step = by => {
      if (saved.shuffle) load(Math.floor(Math.random() * mini.queue.length));
      else load(mini.index + by);
      play();
    };
    const toggle = makeButton('fa-play', 'চালু / বিরতি', () => (audio.paused ? play() : audio.pause()));
    const icon = () => { toggle.firstChild.className = `fa ${audio.paused ? 'fa-play' : 'fa-pause'}`; };
    audio.addEventListener('play', icon);
    audio.addEventListener('pause', icon);
    audio.addEventListener('timeupdate', () => {
      if (audio.duration) seek.value = audio.currentTime / audio.duration * 1000;
    });
    audio.addEventListener('ended', () => {
      if (saved.repeat === 'one') { audio.currentTime = 0; play(); }
      else if (saved.repeat === 'all' || saved.shuffle || mini.index < mini.queue.length - 1) step(1);
    });
    seek.addEventListener('input', () => {
      if (audio.duration) audio.currentTime = seek.value / 1000 * audio.duration;
    });

    bar.append(
      makeButton('fa-step-backward', 'আগের গান', () => step(-1)), toggle,
      makeButton('fa-step-forward', 'পরের গান', () => step(1)), title, seek,
      makeButton('fa-times', 'বন্ধ করুন', () => {
        removeMini();
        started = false;
        sessionStorage.removeItem(QUEUE);
        sessionStorage.removeItem(NOW);
      }));
    mini = { audio, bar, queue: saved.queue, index: saved.index };
    document.body.append(audio, bar);
    document.body.classList.add('has-mini-player');
    load(saved.index);
    seekWhenReady(audio, saved.time);
    started = true;
    if (saved.playing) resume(audio, play);
    offerThisList();
  }

  window.miniTrack = () => (mini ? mini.queue[mini.index] : null);

  // ---- saving -------------------------------------------------------------

  // Media events don't bubble, so listen in the capture phase.
  document.addEventListener('playing', () => { if (waiting) waiting(); started = true; save(); }, true);
  document.addEventListener('pause', save, true);
  document.addEventListener('timeupdate', () => { if (Date.now() - lastWrite > 2000) save(); }, true);
  document.addEventListener('loadstart', e => {
    if (mini && e.target !== mini.audio) removeMini(); // the full player took over
    save();
  }, true);
  document.addEventListener('click', e => {
    if (e.target.closest && e.target.closest('#song-list li[data-id]')) {
      picked = true;
      const offer = document.getElementById('play-this-list');
      if (offer) offer.remove();
    }
  }, true);
  window.addEventListener('pagehide', () => { save(); leaving = true; });
  // A page restored by the back button holds an old position: start it afresh.
  window.addEventListener('pageshow', e => { if (e.persisted) location.reload(); });

  document.addEventListener('DOMContentLoaded', () => {
    const player = document.getElementById('player-root');
    if (saved && (!player || player.hidden)) startMini();
  });
})();
