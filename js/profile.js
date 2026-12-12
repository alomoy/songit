// "Who am I" on account.html: Google photo, email and an editable display name
// (table in supabase/profiles.sql). Without a saved name, Google's is shown.
(function () {
  const $ = id => document.getElementById(id);
  let loadedFor = null;

  async function load() {
    const user = window.sbUser || null;
    $('profile').hidden = !user;
    const uid = user ? user.id : null;
    if (uid === loadedFor) return;
    loadedFor = uid;
    $('profile-form').hidden = true;
    $('profile-message').textContent = '';
    if (!user) return;

    const meta = user.user_metadata || {};
    const googleName = meta.full_name || meta.name || user.email;
    $('profile-name').textContent = googleName;
    $('profile-email').textContent = user.email;
    $('profile-input').value = googleName.slice(0, 40);
    $('profile-photo').hidden = !meta.avatar_url;
    if (meta.avatar_url) $('profile-photo').src = meta.avatar_url;

    const { data, error } = await sb.from('profiles').select('display_name').eq('user_id', uid);
    if (error) return console.error(error.message); // e.g. profiles.sql not run yet
    if (uid !== loadedFor || !data.length) return;
    $('profile-name').textContent = data[0].display_name;
    $('profile-input').value = data[0].display_name;
  }

  $('profile-edit').addEventListener('click', () => {
    $('profile-form').hidden = !$('profile-form').hidden;
    $('profile-message').textContent = '';
    if (!$('profile-form').hidden) $('profile-input').focus();
  });

  $('profile-form').addEventListener('submit', async e => {
    e.preventDefault();
    const name = $('profile-input').value.trim().replace(/\s+/g, ' ');
    if (name.length < 2) {
      $('profile-message').textContent = 'নাম অন্তত ২ অক্ষরের হতে হবে।';
      return;
    }
    const { error } = await sb.from('profiles').upsert(
      { user_id: sbUser.id, display_name: name, updated_at: new Date().toISOString() });
    if (error) {
      console.error(error.message);
      $('profile-message').textContent = 'নাম সংরক্ষণ করা গেল না।';
      return;
    }
    $('profile-name').textContent = name;
    $('profile-form').hidden = true;
    $('profile-message').textContent = 'নাম সংরক্ষিত হয়েছে।';
  });

  $('profile-photo').addEventListener('error', () => { $('profile-photo').hidden = true; });
  document.addEventListener('auth:change', load);
  load(); // sign-in may already be done
})();
