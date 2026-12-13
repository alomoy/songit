// Long song lists: only the first rows are laid out, and more appear as the
// user scrolls. Every row stays in the page; pages still search, filter and
// play the whole list and pass the matching rows, in order, to pageRows().
(function () {
  const STEP = 50;
  let rows = [];
  let shown = STEP;
  let lastKey;
  let sentinel = null;
  let observer = null;

  function apply() {
    rows.forEach((li, i) => li.classList.toggle('beyond', i >= shown));
    if (typeof markWrappedRows === 'function') markWrappedRows();
  }

  // Observing again makes the observer report once more, so a tall screen
  // keeps filling until the end of the list is out of reach.
  function watch() {
    observer.unobserve(sentinel);
    if (shown < rows.length) observer.observe(sentinel);
  }

  function setUp() {
    sentinel = document.createElement('div');
    document.getElementById('song-list').after(sentinel);
    observer = new IntersectionObserver(entries => {
      if (!entries[entries.length - 1].isIntersecting) return;
      shown += STEP;
      apply();
      watch();
    }, { rootMargin: '0px 0px 800px 0px' });
  }

  // key: pass the same value when redrawing the same list (e.g. after a
  // favorite changes) so it does not shrink back to the first rows.
  window.pageRows = function (list, key) {
    if (!sentinel) setUp();
    if (key === undefined || key !== lastKey) shown = STEP;
    lastKey = key;
    rows = list;
    apply();
    watch();
  };
})();
