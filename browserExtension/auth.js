const BACKEND = "http://localhost:8000";

function switchTab(tab) {
  document.getElementById('login-form').classList.toggle('form-hidden', tab !== 'login');
  document.getElementById('register-form').classList.toggle('form-hidden', tab !== 'register');
  document.getElementById('tab-login').classList.toggle('active', tab === 'login');
  document.getElementById('tab-register').classList.toggle('active', tab === 'register');
  clearErrors();
}

function clearErrors() {
  ['login-email-err','login-pass-err','reg-name-err','reg-email-err','reg-pass-err'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = '';
  });
  ['login-email','login-password','reg-name','reg-email','reg-password'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.remove('error-input');
  });
  const se = document.getElementById('server-error');
  if (se) se.classList.remove('show');
}

function showServerError(msg) {
  const el = document.getElementById('server-error');
  el.textContent = msg;
  el.classList.add('show');
}

function setLoading(btnId, loading) {
  const btn = document.getElementById(btnId);
  btn.disabled = loading;
  btn.textContent = loading ? 'Please wait...' : (btnId === 'login-btn' ? 'Login' : 'Create Account');
}

function goToPopup() {
  window.location.replace(chrome.runtime.getURL('pop.html'));
}

// ── Clear ALL previous user data before saving new user ──────
// This ensures a new user never sees the previous user's stats,
// whitelist or any other cached data in blocked.html, pop.html etc.
function clearPreviousUserData(callback) {
  chrome.storage.local.remove([
    'fg_stats',       // session stats (blocks, focus minutes, streak)
    'fg_whitelist',   // whitelist is user-specific, load fresh from DB
    'fg_paused',      // don't carry over pause state
    'fg_last_active', // streak tracking
  ], callback);
}

async function handleLogin() {
  clearErrors();
  const email    = document.getElementById('login-email').value.trim();
  const password = document.getElementById('login-password').value;
  let valid = true;

  if (!email) {
    document.getElementById('login-email-err').textContent = 'Email is required';
    document.getElementById('login-email').classList.add('error-input');
    valid = false;
  }
  if (!password) {
    document.getElementById('login-pass-err').textContent = 'Password is required';
    document.getElementById('login-password').classList.add('error-input');
    valid = false;
  }
  if (!valid) return;

  setLoading('login-btn', true);
  try {
    const res  = await fetch(`${BACKEND}/api/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: email.toLowerCase(), password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Login failed');

    // Step 1: Remove all previous user data
    clearPreviousUserData(() => {
      // Step 2: Save new user's token and info
      chrome.storage.local.set({
        fg_token: data.token,
        fg_user:  data.user,
      }, () => {
        goToPopup();
      });
    });

  } catch (err) {
    showServerError('❌ ' + (err.message || 'Cannot connect to backend'));
  } finally {
    setLoading('login-btn', false);
  }
}

async function handleRegister() {
  clearErrors();
  const name     = document.getElementById('reg-name').value.trim();
  const email    = document.getElementById('reg-email').value.trim();
  const password = document.getElementById('reg-password').value;
  let valid = true;

  if (!name) {
    document.getElementById('reg-name-err').textContent = 'Name is required';
    document.getElementById('reg-name').classList.add('error-input');
    valid = false;
  }
  if (!email || !/\S+@\S+\.\S+/.test(email)) {
    document.getElementById('reg-email-err').textContent = 'Valid email is required';
    document.getElementById('reg-email').classList.add('error-input');
    valid = false;
  }
  if (!password || password.length < 6) {
    document.getElementById('reg-pass-err').textContent = 'Minimum 6 characters';
    document.getElementById('reg-password').classList.add('error-input');
    valid = false;
  }
  if (!valid) return;

  setLoading('reg-btn', true);
  try {
    const res  = await fetch(`${BACKEND}/api/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, email: email.toLowerCase(), password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Registration failed');

    // Step 1: Remove all previous user data
    clearPreviousUserData(() => {
      // Step 2: Save new user's token and info
      chrome.storage.local.set({
        fg_token: data.token,
        fg_user:  data.user,
      }, () => {
        goToPopup();
      });
    });

  } catch (err) {
    showServerError('❌ ' + (err.message || 'Cannot connect to backend'));
  } finally {
    setLoading('reg-btn', false);
  }
}

// Enter key support
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return;
  const loginHidden = document.getElementById('login-form').classList.contains('form-hidden');
  if (!loginHidden) handleLogin();
  else handleRegister();
});

// Init
document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('tab-login').addEventListener('click',    () => switchTab('login'));
  document.getElementById('tab-register').addEventListener('click', () => switchTab('register'));
  document.getElementById('login-btn').addEventListener('click',    handleLogin);
  document.getElementById('reg-btn').addEventListener('click',      handleRegister);

  // Already logged in? Go to popup
  chrome.storage.local.get(['fg_token'], (r) => {
    if (r.fg_token) goToPopup();
  });
});
