/* Единый аккаунт для всех игр: вход/регистрация, JWT, прогресс и имя игрока.
 * Работает без внешних библиотек и CDN. Гость может играть, но его прогресс
 * живёт только в sessionStorage текущей вкладки и не синхронизируется.
 */
(function () {
  'use strict';
  if (window.GamesAccount) return;

  var TOKEN_KEY = 'games_account_token_v1';
  var USER_KEY = 'games_account_user_v1';
  var API_BASE = location.protocol === 'file:' ? '' : '/api';
  var listeners = [];
  var queued = Object.create(null);
  var queueTimers = Object.create(null);

  function safeLocalGet(key) {
    try { return window.localStorage.getItem(key); } catch (_) { return null; }
  }
  function safeLocalSet(key, val) {
    try {
      if (val == null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, val);
    } catch (_) {}
  }
  function parseJson(text, fallback) {
    try { return text ? JSON.parse(text) : fallback; } catch (_) { return fallback; }
  }

  var state = {
    token: safeLocalGet(TOKEN_KEY) || '',
    user: parseJson(safeLocalGet(USER_KEY), null),
    ready: false,
    busy: false,
    modalOpen: false,
    view: 'auth',
    promoLoaded: false
  };
  if (!state.token || !state.user || !state.user.username) {
    state.token = '';
    state.user = null;
  }

  function api(path, options) {
    options = options || {};
    if (location.protocol === 'file:' || !API_BASE) {
      return Promise.reject(Object.assign(new Error('Откройте игру через сервер, чтобы войти в аккаунт.'), { network: true }));
    }
    var headers = { 'Accept': 'application/json' };
    var init = { method: options.method || 'GET', headers: headers, cache: 'no-store' };
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    if (options.token || state.token) headers['Authorization'] = 'Bearer ' + (options.token || state.token);
    if (options.keepalive) init.keepalive = true;
    return fetch(API_BASE + path, init).catch(function () {
      throw Object.assign(new Error('Нет связи с сервером аккаунтов. Проверьте, что сервер запущен.'), { network: true });
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (data) {
        if (!response.ok) {
          var message = (data && data.error) || ('Ошибка сервера (' + response.status + ')');
          var error = new Error(message);
          error.status = response.status;
          if (response.status === 401 && !options.token && state.token) clearSession(false);
          throw error;
        }
        return data || {};
      });
    });
  }

  function emit(reason) {
    var detail = { user: state.user ? Object.assign({}, state.user) : null, guest: !state.user, reason: reason || 'update' };
    listeners.slice().forEach(function (fn) {
      try { fn(detail.user, detail); } catch (err) { setTimeout(function () { throw err; }, 0); }
    });
    try { window.dispatchEvent(new CustomEvent('games-account-change', { detail: detail })); } catch (_) {}
    updateNameFields();
    renderWidget();
  }

  function setSession(token, user, reason) {
    var hadUser = !!state.user;
    state.token = token || '';
    state.user = user && user.username ? user : null;
    if (state.token && state.user) {
      safeLocalSet(TOKEN_KEY, state.token);
      safeLocalSet(USER_KEY, JSON.stringify(state.user));
    } else {
      safeLocalSet(TOKEN_KEY, null);
      safeLocalSet(USER_KEY, null);
    }
    if (!hadUser && state.user) migrateGuestValues();
    emit(reason || 'update');
    if (reason === 'login' || reason === 'register') {
      var shouldReload = gameSyncs.some(function (cfg) { return cfg.reloadOnAuthChange; });
      if (shouldReload) setTimeout(function () { location.reload(); }, 30);
    }
  }

  function clearSession(shouldEmit, reason) {
    var wasLogged = !!state.user;
    state.token = '';
    state.user = null;
    safeLocalSet(TOKEN_KEY, null);
    safeLocalSet(USER_KEY, null);
    if (wasLogged && (reason === 'logout' || reason === 'expired')) clearAccountValuesForSyncs();
    if (shouldEmit !== false) emit(reason || 'update');
    if (wasLogged && reason === 'logout') {
      var shouldReload = gameSyncs.some(function (cfg) { return cfg.reloadOnAuthChange; });
      if (shouldReload) setTimeout(function () { location.reload(); }, 30);
    }
  }

  function isLoggedIn() { return !!(state.token && state.user); }
  function getUser() { return state.user ? Object.assign({}, state.user) : null; }
  function getUsername() { return state.user ? state.user.username : ''; }
  function getAuthToken() { return state.token || ''; }
  function getDisplayName(fallback) { return state.user ? state.user.username : (fallback || 'Гость'); }

  var readyResolve;
  var readyPromise = new Promise(function (resolve) { readyResolve = resolve; });
  function finishReady() {
    if (state.ready) return;
    state.ready = true;
    readyResolve(state.user ? Object.assign({}, state.user) : null);
    runGameSyncs();
  }
  function restoreSession() {
    if (!state.token) { finishReady(); return; }
    api('/auth/me').then(function (data) {
      if (data && data.user) {
        state.user = data.user;
        safeLocalSet(USER_KEY, JSON.stringify(state.user));
        state.progress = Array.isArray(data.progress) ? data.progress : [];
      }
      finishReady();
      emit('restore');
    }).catch(function (err) {
      if (err && err.status === 401) clearSession(true, 'expired');
      finishReady();
      renderWidget();
    });
  }

  // ---------- прогресс ----------
  function pullProgress(game) {
    if (!isLoggedIn()) return Promise.resolve(null);
    return api('/progress/' + encodeURIComponent(game)).then(function (res) {
      return { data: res && res.data != null ? res.data : null, updatedAt: Number(res && res.updatedAt) || 0 };
    }).catch(function (err) {
      if (err && err.status === 401) clearSession(true);
      return null;
    });
  }

  function saveProgress(game, data, options) {
    if (!isLoggedIn() || !data || typeof data !== 'object') return Promise.resolve(false);
    return api('/progress/' + encodeURIComponent(game), {
      method: 'PUT',
      body: { data: data },
      keepalive: !!(options && options.keepalive)
    }).then(function () { return true; }).catch(function (err) {
      if (err && err.status === 401) clearSession(true);
      return false;
    });
  }

  function queueProgress(game, data, delay) {
    if (!isLoggedIn() || !data || typeof data !== 'object') return;
    queued[game] = data;
    if (queueTimers[game]) clearTimeout(queueTimers[game]);
    queueTimers[game] = setTimeout(function () {
      queueTimers[game] = null;
      var payload = queued[game];
      delete queued[game];
      if (payload) saveProgress(game, payload, { keepalive: false });
    }, delay == null ? 800 : delay);
  }

  function flushQueued() {
    Object.keys(queued).forEach(function (game) {
      if (queueTimers[game]) { clearTimeout(queueTimers[game]); queueTimers[game] = null; }
      var payload = queued[game];
      delete queued[game];
      if (payload) saveProgress(game, payload, { keepalive: true });
    });
  }

  // ---------- синхронизация прогресса игр с аккаунтом ----------
  var gameSyncs = [];
  var startedSyncs = Object.create(null);

  function snapshotLocal(keys) {
    var out = {};
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i];
      var val = safeLocalGet(key);
      if (val != null) out[key] = val;
    }
    return out;
  }

  function applyLocalValues(keys, values) {
    var changed = false;
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i];
      var next = typeof values[key] === 'string' ? values[key] : null;
      var cur = safeLocalGet(key);
      if (next == null) {
        if (cur != null) { safeLocalSet(key, null); changed = true; }
      } else if (cur !== next) {
        safeLocalSet(key, next);
        changed = true;
      }
    }
    return changed;
  }

  function migrateGuestValues() {
    try {
      for (var c = 0; c < gameSyncs.length; c++) {
        var keys = gameSyncs[c].keys;
        for (var i = 0; i < keys.length; i++) {
          var key = keys[i];
          if (safeLocalGet(key) == null) {
            var guestVal = window.sessionStorage.getItem(key);
            if (guestVal != null) safeLocalSet(key, guestVal);
          }
        }
      }
    } catch (_) {}
  }

  function clearAccountValuesForSyncs() {
    for (var c = 0; c < gameSyncs.length; c++) {
      var keys = gameSyncs[c].keys;
      for (var i = 0; i < keys.length; i++) safeLocalSet(keys[i], null);
    }
  }

  function runGameSync(config) {
    if (!config || startedSyncs[config.game] || !isLoggedIn()) return Promise.resolve(false);
    startedSyncs[config.game] = true;
    var snapshot = snapshotLocal(config.keys);
    return pullProgress(config.game).then(function (res) {
      if (!isLoggedIn() || !res) return false;
      var data = res.data;
      var values = data && data.v === 1 && data.values && typeof data.values === 'object' ? data.values : null;
      if (values) {
        var changed = applyLocalValues(config.keys, values);
        if (changed && config.reloadOnApplied) {
          setTimeout(function () { location.reload(); }, 20);
        }
        return changed;
      }
      if (Object.keys(snapshot).length) {
        saveProgress(config.game, { v: 1, values: snapshot });
      }
      return false;
    });
  }

  function runGameSyncs() {
    gameSyncs.slice().forEach(function (cfg) { runGameSync(cfg); });
  }

  function registerGameSync(game, keys, options) {
    options = options || {};
    if (!game || !Array.isArray(keys)) return;
    for (var i = 0; i < gameSyncs.length; i++) {
      if (gameSyncs[i].game === game) return;
    }
    var config = {
      game: game,
      keys: keys.slice(),
      reloadOnApplied: options.reloadOnApplied !== false,
      reloadOnAuthChange: options.reloadOnAuthChange !== false
    };
    gameSyncs.push(config);
    if (state.ready) runGameSync(config);
  }

  function queueGameSave(game) {
    if (!isLoggedIn()) return;
    for (var i = 0; i < gameSyncs.length; i++) {
      if (gameSyncs[i].game === game) {
        queueProgress(game, { v: 1, values: snapshotLocal(gameSyncs[i].keys) });
        return;
      }
    }
  }

  // ---------- хранилище: аккаунт -> localStorage, гость -> sessionStorage ----------
  function activeStorage() {
    try { return isLoggedIn() ? window.localStorage : window.sessionStorage; } catch (_) { return null; }
  }
  function storageGet(key) {
    try { var s = activeStorage(); return s ? s.getItem(key) : null; } catch (_) { return null; }
  }
  function storageSet(key, value) {
    try { var s = activeStorage(); if (s) s.setItem(key, value); return true; } catch (_) { return false; }
  }
  function storageRemove(key) {
    try { var s = activeStorage(); if (s) s.removeItem(key); } catch (_) {}
  }

  // ---------- имя из аккаунта ----------
  function applyNameField(input) {
    if (!input) return;
    if (!input.dataset.gaccPlaceholder) input.dataset.gaccPlaceholder = input.getAttribute('placeholder') || '';
    input.dataset.accountName = '1';
    if (isLoggedIn()) {
      if (!input.dataset.gaccApplied) {
        input.dataset.gaccGuestValue = input.value || '';
        input.dataset.gaccApplied = state.user.username;
      } else if (input.dataset.gaccApplied !== state.user.username) {
        input.dataset.gaccApplied = state.user.username;
      }
      input.value = state.user.username;
      input.readOnly = true;
      input.classList.add('account-locked');
      input.title = 'Имя из аккаунта: ' + state.user.username;
      input.setAttribute('placeholder', state.user.username);
    } else {
      if (input.dataset.gaccApplied) {
        if (input.value === input.dataset.gaccApplied || !input.value) {
          input.value = input.dataset.gaccGuestValue || '';
        }
        delete input.dataset.gaccApplied;
        delete input.dataset.gaccGuestValue;
      }
      input.readOnly = false;
      input.classList.remove('account-locked');
      input.title = '';
      input.setAttribute('placeholder', input.dataset.gaccPlaceholder || 'Ваше имя');
    }
  }
  function updateNameFields() {
    var fields = document.querySelectorAll('input[data-account-name]');
    for (var i = 0; i < fields.length; i++) applyNameField(fields[i]);
  }

  // ---------- виджет и модальное окно ----------
  var STYLE_ID = 'gacc-style';
  function injectStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var css = ''
      + '.gacc-floating{position:fixed;left:calc(14px + env(safe-area-inset-left, 0px));bottom:calc(14px + env(safe-area-inset-bottom, 0px));z-index:12000;display:flex;flex-direction:column;gap:8px;align-items:flex-start;pointer-events:none;}'
      + '.gacc-slot{display:flex;align-items:center;gap:10px;flex-wrap:wrap;pointer-events:auto;}'
      + '.gacc-trigger{pointer-events:auto;display:inline-flex;align-items:center;gap:9px;max-width:min(270px,calc(100vw - 28px));min-height:44px;min-width:44px;padding:6px 13px 6px 7px;border:1px solid rgba(94,231,255,.32);border-radius:999px;background:rgba(6,18,27,.94);color:#e9f8fc;font:650 13px/1.1 "Inter","Segoe UI",system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 26px rgba(0,0,0,.35);transition:border-color .15s,transform .15s,background .15s;}'
      + '.gacc-trigger:hover{border-color:rgba(94,231,255,.75);background:rgba(10,29,41,.96);transform:translateY(-1px);}'
      + '.gacc-trigger:focus-visible{border-color:rgba(94,231,255,.9);background:rgba(10,29,41,.96);outline:3px solid #5ee7ff;outline-offset:3px;}'
      + '.gacc-trigger:active{transform:translateY(0);}'
      + '.gacc-avatar{display:grid;place-items:center;flex:0 0 28px;width:28px;height:28px;border-radius:50%;background:linear-gradient(135deg,#5ee7ff,#a7ff5e);color:#04121a;font:800 13px/1 "Inter","Segoe UI",system-ui,sans-serif;text-transform:uppercase;}'
      + '.gacc-logged .gacc-avatar{background:linear-gradient(135deg,#a7ff5e,#5ee7ff);}'
      + '.gacc-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:155px;}'
      + '.gacc-sub{color:#8fb2bf;font-size:11px;font-weight:600;letter-spacing:.02em;white-space:nowrap;}'
      + '.gacc-dot{width:7px;height:7px;border-radius:50%;background:#a7ff5e;box-shadow:0 0 8px rgba(167,255,94,.8);flex:0 0 auto;}'
      + '.gacc-overlay{position:fixed;inset:0;z-index:13000;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(2,8,13,.86);animation:gaccFade .16s ease;height:100vh;height:100dvh;height:var(--gacc-vh, 100dvh);}'
      + '.gacc-overlay[hidden]{display:none;}'
      + '@keyframes gaccFade{from{opacity:0}to{opacity:1}}'
      + '.gacc-modal{width:min(440px,100%);max-height:calc(100vh - 32px);max-height:calc(100dvh - 32px);max-height:calc(var(--gacc-vh, 100dvh) - 32px);overflow:auto;border:1px solid rgba(94,231,255,.28);border-radius:22px;background:linear-gradient(165deg,#0b2130,#06121c 68%);color:#e9f8fc;padding:22px;box-shadow:0 30px 80px rgba(0,0,0,.55);font-family:"Inter","Segoe UI",system-ui,sans-serif;position:relative;}'
      + '.gacc-modal *{box-sizing:border-box;}'
      + '.gacc-close{position:absolute;top:10px;right:10px;width:44px;height:44px;border-radius:50%;border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.04);color:#cfe4eb;font-size:20px;line-height:1;cursor:pointer;}'
      + '.gacc-close:hover{background:rgba(255,255,255,.12);color:#fff;}'
      + '.gacc-kicker{margin:0 0 6px;color:#5ee7ff;font:700 10.5px/1.2 ui-monospace,monospace;letter-spacing:.16em;text-transform:uppercase;}'
      + '.gacc-title{margin:0 0 8px;font-size:23px;line-height:1.1;letter-spacing:-.02em;padding-right:34px;}'
      + '.gacc-lead{margin:0 0 16px;color:#94b3c0;font-size:13px;line-height:1.5;}'
      + '.gacc-tabs{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:4px;margin-bottom:14px;border-radius:13px;background:rgba(255,255,255,.045);border:1px solid rgba(255,255,255,.07);}'
      + '.gacc-tab{min-height:44px;padding:9px 10px;border:0;border-radius:9px;background:transparent;color:#96b4c1;font:700 13px/1.2 "Inter","Segoe UI",system-ui,sans-serif;cursor:pointer;}'
      + '.gacc-tab.active{background:rgba(94,231,255,.16);color:#e9f8fc;box-shadow:inset 0 0 0 1px rgba(94,231,255,.28);}'
      + '.gacc-field{display:flex;flex-direction:column;gap:6px;margin-bottom:12px;}'
      + '.gacc-field label{color:#9ab9c5;font:700 11px/1.2 ui-monospace,monospace;letter-spacing:.06em;text-transform:uppercase;}'
      + '.gacc-input{width:100%;min-height:44px;padding:10px 13px;border-radius:12px;border:1px solid rgba(255,255,255,.14);background:rgba(3,12,19,.75);color:#f2fbff;font:500 15px/1.3 "Inter","Segoe UI",system-ui,sans-serif;outline:none;}'
      + '.gacc-input:focus{border-color:#5ee7ff;box-shadow:0 0 0 3px rgba(94,231,255,.14);}'
      + '.gacc-input.account-locked,input.account-locked{opacity:.85;border-color:rgba(167,255,94,.3);cursor:default;}'
      + '.gacc-hint{color:#7f9eab;font-size:11.5px;line-height:1.45;margin:-5px 0 12px;}'
      + '.gacc-error{min-height:18px;margin:0 0 10px;color:#ff8aa4;font-size:12.5px;line-height:1.35;}'
      + '.gacc-error.ok{color:#a7ff5e;}'
      + '.gacc-submit{width:100%;min-height:46px;border:0;border-radius:13px;background:linear-gradient(135deg,#5ee7ff,#8ef5c0);color:#04141d;font:800 14px/1.1 "Inter","Segoe UI",system-ui,sans-serif;letter-spacing:.02em;cursor:pointer;transition:filter .15s,transform .15s;}'
      + '.gacc-submit:hover:not(:disabled){filter:brightness(1.05);transform:translateY(-1px);}'
      + '.gacc-submit:disabled{opacity:.55;cursor:wait;}'
      + '.gacc-guest-link{display:block;width:100%;min-height:44px;margin-top:10px;padding:10px;border:1px solid rgba(255,255,255,.1);border-radius:12px;background:rgba(255,255,255,.03);color:#b9d3dd;font:650 13px/1.2 "Inter","Segoe UI",system-ui,sans-serif;cursor:pointer;}'
      + '.gacc-guest-link:hover{background:rgba(255,255,255,.08);}'
      + '.gacc-note{margin:14px 0 0;padding:11px 12px;border-radius:12px;border:1px solid rgba(255,184,94,.22);background:rgba(255,184,94,.07);color:#d7c4a4;font-size:12px;line-height:1.5;}'
      + '.gacc-account-head{display:flex;align-items:center;gap:13px;margin-bottom:16px;}'
      + '.gacc-big-avatar{display:grid;place-items:center;width:52px;height:52px;border-radius:17px;background:linear-gradient(135deg,#5ee7ff,#a7ff5e);color:#04121a;font:800 22px/1 "Inter","Segoe UI",system-ui,sans-serif;text-transform:uppercase;flex:0 0 auto;}'
      + '.gacc-username{margin:0;font-size:21px;line-height:1.15;word-break:break-word;}'
      + '.gacc-since{margin:4px 0 0;color:#88a8b6;font-size:12px;}'
      + '.gacc-progress-box{margin:14px 0;padding:12px 13px;border-radius:13px;border:1px solid rgba(94,231,255,.16);background:rgba(3,12,19,.5);font-size:12.5px;color:#b9d3dd;line-height:1.5;}'
      + '.gacc-progress-box b{color:#e9f8fc;}'
      + '.gacc-logout{width:100%;min-height:42px;margin-top:4px;border-radius:12px;border:1px solid rgba(255,122,156,.35);background:rgba(255,94,138,.1);color:#ffb5c5;font:700 13px/1.2 "Inter","Segoe UI",system-ui,sans-serif;cursor:pointer;}'
      + '.gacc-logout:hover{background:rgba(255,94,138,.2);}'
      + '.gacc-guest-badge{display:inline-flex;align-items:center;gap:6px;margin-left:4px;padding:3px 8px;border-radius:999px;background:rgba(255,184,94,.14);border:1px solid rgba(255,184,94,.3);color:#ffd9a6;font-size:11px;font-weight:700;white-space:nowrap;}'
      + '@media (max-width:640px){.gacc-floating{left:calc(10px + env(safe-area-inset-left, 0px));bottom:calc(10px + env(safe-area-inset-bottom, 0px));}.gacc-trigger{padding:5px 11px 5px 6px;}.gacc-name{max-width:110px;}.gacc-modal{padding:18px;border-radius:18px;}.gacc-title{font-size:20px;}.gacc-overlay{padding:calc(10px + env(safe-area-inset-top, 0px)) 10px calc(10px + env(safe-area-inset-bottom, 0px));}}';
    var style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = css;
    (document.head || document.documentElement).appendChild(style);
  }

  var rootEl = null;
  var triggerHost = null;
  var modalEl = null;
  var overlayEl = null;
  var modalPrevFocus = null;
  var backgroundInertSaved = [];

  function notifyModalOpen(open) {
    try {
      window.dispatchEvent(new CustomEvent('games-account-modal', { detail: { open: !!open } }));
    } catch (_) {}
  }

  function setBackgroundInert(on) {
    var body = document.body || document.documentElement;
    if (!body) return;
    if (on) {
      backgroundInertSaved = [];
      var children = body.children;
      for (var i = 0; i < children.length; i++) {
        var el = children[i];
        if (el === overlayEl || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
        backgroundInertSaved.push({
          el: el,
          hadInertAttr: el.hasAttribute('inert'),
          hadAriaHidden: el.getAttribute('aria-hidden')
        });
        if ('inert' in el) el.inert = true;
        else el.setAttribute('inert', '');
        el.setAttribute('aria-hidden', 'true');
      }
      if (overlayEl) overlayEl.classList.add('games-account-modal');
    } else {
      for (var j = 0; j < backgroundInertSaved.length; j++) {
        var rec = backgroundInertSaved[j];
        if (!rec || !rec.el) continue;
        if (rec.hadInertAttr) rec.el.setAttribute('inert', '');
        else if ('inert' in rec.el) rec.el.inert = false;
        else rec.el.removeAttribute('inert');
        if (rec.hadAriaHidden === null) rec.el.removeAttribute('aria-hidden');
        else rec.el.setAttribute('aria-hidden', rec.hadAriaHidden);
      }
      backgroundInertSaved = [];
      if (overlayEl) overlayEl.classList.remove('games-account-modal');
    }
  }

  function getModalFocusable() {
    if (!modalEl) return [];
    var selector = 'a[href], button:not([disabled]), input:not([disabled]), ' +
      'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    return Array.prototype.slice.call(modalEl.querySelectorAll(selector)).filter(function (el) {
      return !el.hidden && el.getClientRects().length > 0;
    });
  }

  function trapAccountTab(event) {
    var items = getModalFocusable();
    if (!items.length) { event.preventDefault(); return; }
    var first = items[0];
    var last = items[items.length - 1];
    var idx = items.indexOf(document.activeElement);
    if (event.shiftKey) {
      if (idx <= 0) { event.preventDefault(); last.focus(); }
    } else if (idx === -1 || idx === items.length - 1) {
      event.preventDefault(); first.focus();
    }
  }

  function escapeHtml(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, function (ch) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
    });
  }

  function ensureWidget() {
    if (rootEl) return;
    injectStyles();
    var slot = document.querySelector('[data-account-widget]');
    rootEl = document.createElement('div');
    if (slot) {
      rootEl.className = 'gacc-slot';
      slot.appendChild(rootEl);
    } else {
      rootEl.className = 'gacc-floating';
      (document.body || document.documentElement).appendChild(rootEl);
    }
    triggerHost = document.createElement('div');
    triggerHost.style.display = 'contents';
    rootEl.appendChild(triggerHost);

    overlayEl = document.createElement('div');
    overlayEl.className = 'gacc-overlay';
    overlayEl.hidden = true;
    overlayEl.setAttribute('role', 'dialog');
    overlayEl.setAttribute('aria-modal', 'true');
    overlayEl.setAttribute('aria-label', 'Аккаунт');
    overlayEl.innerHTML = '<div class="gacc-modal" role="document"></div>';
    (document.body || document.documentElement).appendChild(overlayEl);
    modalEl = overlayEl.querySelector('.gacc-modal');
    overlayEl.addEventListener('pointerdown', function (event) {
      if (event.target === overlayEl) closeModal();
    });
    overlayEl.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { event.preventDefault(); closeModal(); return; }
      if (event.key === 'Tab') { trapAccountTab(event); }
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && state.modalOpen) closeModal();
    });
    renderWidget();
  }

  function renderWidget() {
    if (!rootEl) return;
    if (isLoggedIn()) {
      var letter = (state.user.username[0] || 'U').toUpperCase();
      triggerHost.innerHTML = '<button type="button" class="gacc-trigger gacc-logged" data-gacc-open title="Аккаунт: ' + escapeHtml(state.user.username) + '">'
        + '<span class="gacc-avatar" aria-hidden="true">' + escapeHtml(letter) + '</span>'
        + '<span class="gacc-name">' + escapeHtml(state.user.username) + '</span>'
        + '<span class="gacc-dot" aria-hidden="true"></span></button>';
    } else {
      triggerHost.innerHTML = '<button type="button" class="gacc-trigger gacc-guest" data-gacc-open title="Войти или зарегистрироваться">'
        + '<span class="gacc-avatar" aria-hidden="true">👤</span>'
        + '<span class="gacc-name">Войти</span>'
        + '<span class="gacc-sub">гость</span></button>';
    }
    var btn = triggerHost.querySelector('[data-gacc-open]');
    if (btn) btn.addEventListener('click', function () { openModal(); });
    if (state.modalOpen) renderModal();
  }

  function formatDate(ms) {
    if (!ms) return '';
    try {
      return new Date(ms).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' });
    } catch (_) { return ''; }
  }

  function renderModal() {
    if (!modalEl) return;
    if (isLoggedIn()) {
      var user = state.user;
      var letter = (user.username[0] || 'U').toUpperCase();
      var progressNames = (state.progress || []).map(function (p) { return p.game; });
      var gamesMap = {
        'snake': 'Змейка', 'tanki': 'Танчики', 'chess': 'Шахматы', 'sea-battle': 'Морской бой',
        'solitaire': 'Косынка', 'hill-climb': 'Горный заезд', 'subway-runner': 'Subway Runner'
      };
      var progressHtml = progressNames.length
        ? 'Сохранённый прогресс: <b>' + escapeHtml(progressNames.map(function (g) { return gamesMap[g] || g; }).join(', ')) + '</b>.'
        : 'Прогресс в играх будет сохраняться в аккаунте автоматически.';
      modalEl.innerHTML = '<button type="button" class="gacc-close" data-gacc-close aria-label="Закрыть">×</button>'
        + '<p class="gacc-kicker">Аккаунт · все игры</p>'
        + '<div class="gacc-account-head"><div class="gacc-big-avatar" aria-hidden="true">' + escapeHtml(letter) + '</div>'
        + '<div><h2 class="gacc-username">' + escapeHtml(user.username) + '</h2>'
        + '<p class="gacc-since">' + (user.createdAt ? 'С нами с ' + escapeHtml(formatDate(user.createdAt)) : 'Вы вошли в аккаунт') + '</p></div></div>'
        + '<div class="gacc-progress-box">' + progressHtml + '</div>'
        + '<p class="gacc-lead" style="margin-bottom:12px">Имя из аккаунта автоматически используется в сетевых комнатах, а прогресс доступен с любого устройства в этой сети.</p>'
        + '<button type="button" class="gacc-submit" data-gacc-continue>Продолжить игру</button>'
        + '<button type="button" class="gacc-logout" data-gacc-logout>Выйти из аккаунта</button>';
    } else {
      var register = state.view === 'register';
      modalEl.innerHTML = '<button type="button" class="gacc-close" data-gacc-close aria-label="Закрыть">×</button>'
        + '<p class="gacc-kicker">Аккаунт · все игры</p>'
        + '<h2 class="gacc-title">' + (register ? 'Регистрация' : 'Вход в аккаунт') + '</h2>'
        + '<p class="gacc-lead">Один аккаунт для всех игр: имя подставляется в комнатах, прогресс сохраняется на сервере.</p>'
        + '<div class="gacc-tabs" role="tablist">'
        + '<button type="button" class="gacc-tab' + (!register ? ' active' : '') + '" data-gacc-tab="login" role="tab" aria-selected="' + (!register) + '">Вход</button>'
        + '<button type="button" class="gacc-tab' + (register ? ' active' : '') + '" data-gacc-tab="register" role="tab" aria-selected="' + register + '">Регистрация</button>'
        + '</div>'
        + '<form data-gacc-form novalidate>'
        + '<div class="gacc-field"><label for="gacc-username">Логин</label>'
        + '<input class="gacc-input" id="gacc-username" name="username" type="text" maxlength="20" minlength="3" autocomplete="username" autocapitalize="off" spellcheck="false" placeholder="Например, Ара" required></div>'
        + '<div class="gacc-field"><label for="gacc-password">Пароль</label>'
        + '<input class="gacc-input" id="gacc-password" name="password" type="password" maxlength="128" minlength="6" autocomplete="' + (register ? 'new-password' : 'current-password') + '" placeholder="' + (register ? 'Не короче 6 символов' : 'Ваш пароль') + '" required></div>'
        + (register ? '<p class="gacc-hint">Логин: 3–20 символов (буквы, цифры, точка, дефис, подчёркивание). Пароль хранится только в виде Argon2id-хеша.</p>' : '')
        + '<p class="gacc-error" data-gacc-error role="alert"></p>'
        + '<button type="submit" class="gacc-submit" data-gacc-submit>' + (register ? 'Создать аккаунт' : 'Войти') + '</button>'
        + '</form>'
        + '<button type="button" class="gacc-guest-link" data-gacc-guest>Играть как гость</button>'
        + '<p class="gacc-note">Гостю доступны игры и комнаты, но прогресс, рекорды и сохранения действуют только до закрытия вкладки и не привязываются к имени.</p>';
    }
    bindModal();
  }

  function bindModal() {
    if (!modalEl) return;
    var closeBtn = modalEl.querySelector('[data-gacc-close]');
    if (closeBtn) closeBtn.addEventListener('click', closeModal);
    var cont = modalEl.querySelector('[data-gacc-continue]');
    if (cont) cont.addEventListener('click', closeModal);
    var guest = modalEl.querySelector('[data-gacc-guest]');
    if (guest) guest.addEventListener('click', closeModal);
    var logoutBtn = modalEl.querySelector('[data-gacc-logout]');
    if (logoutBtn) logoutBtn.addEventListener('click', function () {
      logout();
      state.view = 'login';
      renderModal();
    });
    modalEl.querySelectorAll('[data-gacc-tab]').forEach(function (tab) {
      tab.addEventListener('click', function () {
        state.view = tab.getAttribute('data-gacc-tab') === 'register' ? 'register' : 'login';
        renderModal();
        focusFirstField();
      });
    });
    var form = modalEl.querySelector('[data-gacc-form]');
    if (form) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        submitAuthForm(form);
      });
    }
  }

  function showModalError(message, ok) {
    var el = modalEl && modalEl.querySelector('[data-gacc-error]');
    if (!el) return;
    el.textContent = message || '';
    el.classList.toggle('ok', !!ok);
  }

  function focusFirstField() {
    if (!modalEl) return;
    var field = modalEl.querySelector('#gacc-username');
    if (field) setTimeout(function () { try { field.focus({ preventScroll: true }); } catch (_) { field.focus(); } }, 20);
  }

  function submitAuthForm(form) {
    if (state.busy) return;
    var username = (form.querySelector('#gacc-username') || {}).value || '';
    var password = (form.querySelector('#gacc-password') || {}).value || '';
    username = username.trim();
    if (username.length < 3) { showModalError('Логин должен быть не короче 3 символов.'); return; }
    if (password.length < 6) { showModalError('Пароль должен быть не короче 6 символов.'); return; }
    state.busy = true;
    showModalError('');
    var submit = form.querySelector('[data-gacc-submit]');
    if (submit) { submit.disabled = true; submit.textContent = 'Подождите…'; }
    var register = state.view === 'register';
    api(register ? '/auth/register' : '/auth/login', {
      method: 'POST',
      body: { username: username, password: password }
    }).then(function (data) {
      state.busy = false;
      if (!data || !data.token || !data.user) throw new Error('Сервер не вернул данные аккаунта.');
      setSession(data.token, data.user, register ? 'register' : 'login');
      state.progress = [];
      closeModal();
    }).catch(function (err) {
      state.busy = false;
      if (submit) { submit.disabled = false; submit.textContent = register ? 'Создать аккаунт' : 'Войти'; }
      showModalError((err && err.message) || 'Не удалось выполнить вход.');
    });
  }

  function syncAccountViewport() {
    var vv = window.visualViewport;
    var height = vv && vv.height ? vv.height : window.innerHeight;
    if (height && height > 0) {
      document.documentElement.style.setProperty('--gacc-vh', Math.round(height) + 'px');
    }
  }
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', function () {
      if (state.modalOpen) syncAccountViewport();
    });
  }

  function openModal() {
    ensureWidget();
    if (state.modalOpen) return;
    modalPrevFocus = (document.activeElement && document.activeElement !== document.body)
      ? document.activeElement : null;
    state.modalOpen = true;
    syncAccountViewport();
    overlayEl.hidden = false;
    setBackgroundInert(true);
    notifyModalOpen(true);
    renderModal();
    if (isLoggedIn()) {
      var firstBtn = modalEl.querySelector('[data-gacc-continue]') || modalEl.querySelector('.gacc-close');
      if (firstBtn) {
        try { firstBtn.focus({preventScroll:true}); } catch (_) { firstBtn.focus(); }
      }
      api('/progress').then(function (data) {
        state.progress = Array.isArray(data.progress) ? data.progress : [];
        if (state.modalOpen) renderModal();
      }).catch(function () {});
    } else {
      focusFirstField();
    }
  }
  function closeModal() {
    if (!overlayEl || !state.modalOpen) return;
    var prev = modalPrevFocus;
    modalPrevFocus = null;
    state.modalOpen = false;
    overlayEl.hidden = true;
    document.documentElement.style.removeProperty('--gacc-vh');
    setBackgroundInert(false);
    notifyModalOpen(false);
    if (prev && document.contains(prev) && prev.focus && !prev.closest('[inert]')) {
      try { prev.focus({preventScroll:true}); } catch (_) { try { prev.focus(); } catch (__) {} }
    }
  }

  function login(username, password) {
    return api('/auth/login', { method: 'POST', body: { username: username, password: password } }).then(function (data) {
      setSession(data.token, data.user, 'login');
      return data.user;
    });
  }
  function register(username, password) {
    return api('/auth/register', { method: 'POST', body: { username: username, password: password } }).then(function (data) {
      setSession(data.token, data.user, 'register');
      return data.user;
    });
  }
  function logout() {
    if (state.token) api('/auth/logout', { method: 'POST', body: {}, token: state.token }).catch(function () {});
    clearSession(true, 'logout');
  }

  function onChange(fn) {
    if (typeof fn === 'function') listeners.push(fn);
  }

  window.addEventListener('pagehide', flushQueued);
  window.addEventListener('beforeunload', flushQueued);

  function boot() {
    injectStyles();
    ensureWidget();
    restoreSession();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  window.GamesAccount = {
    ready: readyPromise,
    isLoggedIn: isLoggedIn,
    isGuest: function () { return !isLoggedIn(); },
    getUser: getUser,
    getUsername: getUsername,
    getDisplayName: getDisplayName,
    getAuthToken: getAuthToken,
    onChange: onChange,
    openModal: openModal,
    closeModal: closeModal,
    login: login,
    register: register,
    logout: logout,
    pullProgress: pullProgress,
    saveProgress: saveProgress,
    queueProgress: queueProgress,
    flushQueued: flushQueued,
    storageGet: storageGet,
    storageSet: storageSet,
    storageRemove: storageRemove,
    applyNameField: applyNameField,
    updateNameFields: updateNameFields,
    refresh: function () { renderWidget(); updateNameFields(); },
    registerGameSync: registerGameSync,
    queueGameSave: queueGameSave,
    runGameSync: runGameSyncs,
    isReady: function () { return state.ready; },
    GUEST_LIMITS: {
      'solitaire': 'Прогресс гостя хранится только до закрытия вкладки.',
      'hill-climb': 'Гостю недоступны улучшения машин и продолжение заезда с чекпоинта.',
      'subway-runner': 'Гостю недоступны скины и ежедневные миссии, а рекорд не сохраняется после закрытия вкладки.',
      'snake': 'Имя гостя не запоминается в аккаунте, а прогресса в «Змейке» нет.',
      'tanki': 'Имя гостя не привязано к аккаунту.',
      'chess': 'Имя гостя не привязано к аккаунту.',
      'sea-battle': 'Имя гостя не привязано к аккаунту.'
    }
  };
})();
