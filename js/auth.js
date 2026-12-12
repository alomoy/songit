// Google sign-in through Supabase. The publishable key is meant to be public;
// data is protected by row-level security (supabase/schema.sql), not by
// hiding this key. Other scripts listen for "auth:change" and read
// window.sb / window.sbUser.
(function () {
  const authBtn = document.getElementById('auth-btn');
  if (!authBtn || !window.supabase) return; // e.g. the CDN script didn't load

  window.sb = window.supabase.createClient(
    'https://ktxjlvufajleokbepfkk.supabase.co',
    'sb_publishable_yZ8J2B80aaM3RsFvbeS82w_EM22kTv-'
  );
  window.sbUser = null;

  window.sbSignIn = async () => {
    const { error } = await sb.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo: location.origin + location.pathname + location.search },
    });
    if (error) console.error(error.message);
  };

  authBtn.addEventListener('click', () => (sbUser ? sb.auth.signOut() : sbSignIn()));

  sb.auth.onAuthStateChange((event, session) => {
    window.sbUser = session ? session.user : null;
    authBtn.querySelector('span').textContent = sbUser ? 'লগআউট' : 'লগইন';
    authBtn.querySelector('i').className = sbUser ? 'fa fa-sign-out-alt' : 'fa fa-sign-in-alt';
    authBtn.title = sbUser ? sbUser.email : '';
    const accountLink = document.getElementById('account-link');
    if (accountLink) accountLink.hidden = !sbUser;
    // Supabase calls made directly inside this callback can deadlock.
    setTimeout(() => document.dispatchEvent(new CustomEvent('auth:change')), 0);
  });

  authBtn.hidden = false;
})();
