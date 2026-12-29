/* Шахматы — интерфейс: доска, ходы, настройки партии и компьютер-соперник. */
(function () {
  'use strict';

  const E = window.ChessEngine;
  const $ = (id) => document.getElementById(id);

  const LEVEL_NAMES = { easy: 'Лёгкий', medium: 'Средний', hard: 'Сложный' };
  const MODE_NAMES = { ai: 'С компьютером', local: 'Вдвоём', lan: 'По сети' };
  const OFFLINE_SAVE_KEY = 'chess_save_v1';
  const LAN_SESSION_KEY = 'chess_lan_session_v1';
  const LAN_GAME_KEY = 'chess_lan_game_v1';
  const NET_NAME_KEY = 'chess_name';
  const COLOR_NAMES = { w: 'белые', b: 'чёрные' };
  const PIECE_NAMES = {
    K: 'король', Q: 'ферзь', R: 'ладья', B: 'слон', N: 'конь', P: 'пешка',
  };
  const PROMO_ORDER = ['Q', 'R', 'B', 'N'];

  let audioCtx = null;

  const S = {
    state: null,
    settings: { mode: 'ai', side: 'w', level: 'medium' },
    pending: { mode: 'ai', side: 'w', level: 'medium' },
    playerColor: 'w',
    flipped: false,
    selected: null,
    legal: [],
    status: null,
    sanMoves: [],
    capturedBy: { w: [], b: [] },
    snapshots: [],
    lastMove: null,
    thinking: false,
    finished: false,
    resultShown: false,
    startedAt: Date.now(),
    endedAt: null,
    soundOn: readSoundPref(),
    aiToken: 0,
    aiTimer: null,
    resultToken: 0,
    promo: null,
  };

  const NET = {
    ws: null,
    connecting: false,
    open: false,
    token: null,
    code: null,
    room: null,
    playerId: null,
    playerName: '',
    rooms: [],
    queued: null,
    reconnectTimer: null,
    attempts: 0,
    lanGame: false,
    gameId: 0,
    rematchPending: false,
    pingTimer: null,
    intentionalClose: false,
  };

  // ------------------------------------------------------------- DOM
  const boardEl = $('board');
  const promoEl = $('promo');
  const promoList = $('promoList');
  const thinkingBar = $('thinkingBar');
  const statusCard = $('statusCard');
  const statusTitle = $('statusTitle');
  const statusSub = $('statusSub');
  const evalBadge = $('evalBadge');
  const movesEl = $('moves');
  const movesList = $('movesList');
  const movesEmpty = $('movesEmpty');
  const newModal = $('newModal');
  const resultModal = $('resultModal');
  const boardWrap = boardEl.parentElement;
  const lanModal = $('lanModal');
  const lanBtn = $('lanBtn');
  const lanBadge = $('lanBadge');
  const lanHome = $('lanHome');
  const lanLobby = $('lanLobby');

  function readSoundPref() {
    try {
      return storeGet('local', 'chess_sound') !== '0';
    } catch (_) {
      return true;
    }
  }

  function saveSoundPref() {
    try {
      storeSet('local', 'chess_sound', S.soundOn ? '1' : '0');
    } catch (_) { /* ignore */ }
  }

  function accountName() {
    const account = window.GamesAccount;
    if (account && account.isLoggedIn()) return account.getUsername().trim().slice(0, 24);
    return '';
  }

  function unlockAudio() {
    if (audioCtx) return;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) audioCtx = new Ctx();
    } catch (_) { audioCtx = null; }
  }

  function tone(freq, duration, type, gain, delay, endFreq) {
    if (!audioCtx || !S.soundOn) return;
    try {
      const now = audioCtx.currentTime + (delay || 0);
      const osc = audioCtx.createOscillator();
      const vol = audioCtx.createGain();
      osc.type = type || 'sine';
      osc.frequency.setValueAtTime(freq, now);
      if (endFreq) osc.frequency.exponentialRampToValueAtTime(endFreq, now + duration);
      vol.gain.setValueAtTime(0.0001, now);
      vol.gain.exponentialRampToValueAtTime(gain || 0.03, now + 0.012);
      vol.gain.exponentialRampToValueAtTime(0.0001, now + duration);
      osc.connect(vol);
      vol.connect(audioCtx.destination);
      osc.start(now);
      osc.stop(now + duration + 0.03);
    } catch (_) { /* звук не критичен */ }
  }

  function playSound(kind) {
    if (!S.soundOn || !audioCtx) return;
    if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
    if (kind === 'move') {
      tone(330, 0.07, 'sine', 0.035, 0, 250);
    } else if (kind === 'capture') {
      tone(210, 0.1, 'triangle', 0.05, 0, 130);
      tone(150, 0.08, 'sine', 0.035, 0.03);
    } else if (kind === 'check') {
      tone(740, 0.09, 'sine', 0.04);
      tone(880, 0.12, 'sine', 0.038, 0.09);
    } else if (kind === 'end') {
      tone(523, 0.18, 'sine', 0.045);
      tone(659, 0.2, 'sine', 0.04, 0.1);
      tone(784, 0.32, 'sine', 0.04, 0.2);
    } else if (kind === 'undo') {
      tone(260, 0.08, 'sine', 0.03, 0, 340);
    }
  }

  // ------------------------------------------------------------- отрисовка
  function renderBoard() {
    if (!S.state) return;
    const frag = document.createDocumentFragment();
    const targets = new Map();
    if (S.selected !== null) {
      for (const move of S.legal) {
        if (move.from === S.selected) {
          const prev = targets.get(move.to);
          const isCapture = Boolean(move.captured || move.enPassant);
          targets.set(move.to, prev || isCapture);
        }
      }
    }
    const checkSquare = S.status && S.status.check
      ? E.findKing(S.state.board, S.state.turn)
      : -1;

    for (let display = 0; display < 64; display++) {
      const idx = S.flipped ? 63 - display : display;
      const r = E.rankOf(idx);
      const c = E.fileOf(idx);
      const sq = document.createElement('div');
      sq.className = 'sq ' + ((r + c) % 2 === 0 ? 'light' : 'dark');
      sq.dataset.square = String(idx);
      sq.setAttribute('role', 'gridcell');

      if (S.lastMove && (idx === S.lastMove.from || idx === S.lastMove.to)) {
        sq.classList.add('last');
      }
      if (idx === checkSquare) sq.classList.add('check');
      if (idx === S.selected) sq.classList.add('selected');
      if (targets.has(idx)) {
        sq.classList.add('legal');
        if (targets.get(idx)) sq.classList.add('capture');
      }

      const piece = S.state.board[idx];
      if (piece) {
        const span = document.createElement('span');
        const upper = piece.toUpperCase();
        const color = piece === upper ? 'w' : 'b';
        span.className = 'piece ' + color;
        span.dataset.piece = upper;
        span.textContent = E.GLYPHS[upper];
        span.setAttribute('aria-label',
          (color === 'w' ? 'белый ' : 'чёрный ') + PIECE_NAMES[upper]);
        sq.appendChild(span);
      }

      const displayRow = Math.floor(display / 8);
      const displayCol = display % 8;
      if (displayRow === 7) {
        const file = document.createElement('span');
        file.className = 'coord file';
        file.textContent = E.FILES[c];
        sq.appendChild(file);
      }
      if (displayCol === 0) {
        const rank = document.createElement('span');
        rank.className = 'coord rank';
        rank.textContent = String(8 - r);
        sq.appendChild(rank);
      }
      frag.appendChild(sq);
    }
    boardEl.replaceChildren(frag);
  }

  function capturedHTML(list) {
    if (!list || !list.length) return '';
    return list
      .slice()
      .sort((a, b) => E.VALUE[b.toUpperCase()] - E.VALUE[a.toUpperCase()])
      .map((piece) => {
        const color = piece === piece.toUpperCase() ? 'w' : 'b';
        const upper = piece.toUpperCase();
        return '<span class="cp ' + color + '" title="' +
          (color === 'w' ? 'белый ' : 'чёрный ') + PIECE_NAMES[upper] + '">' +
          E.GLYPHS[upper] + '</span>';
      })
      .join('');
  }

  function renderPlayers() {
    const aiMode = S.settings.mode === 'ai';
    const lanMode = S.settings.mode === 'lan';
    const bottomColor = (aiMode || lanMode) ? S.playerColor : 'w';
    const topColor = E.opposite(bottomColor);
    const levelName = LEVEL_NAMES[S.settings.level] || '';

    if (aiMode) {
      $('bottomAvatar').textContent = '🧑';
      $('bottomName').textContent = 'Вы';
      $('bottomSub').textContent = COLOR_NAMES[bottomColor] + ' · ' + levelName;
      $('topAvatar').textContent = '🤖';
      $('topName').textContent = 'Компьютер';
      $('topSub').textContent = COLOR_NAMES[topColor] + ' · ' + levelName;
    } else if (lanMode) {
      const players = (NET.room && NET.room.players) || [];
      const me = players.find((p) => p.id === NET.playerId);
      const opponent = players.find((p) => p.id !== NET.playerId);
      $('bottomAvatar').textContent = bottomColor === 'w' ? '♔' : '♚';
      $('bottomName').textContent = (me && me.name) || NET.playerName || 'Вы';
      $('bottomSub').textContent = COLOR_NAMES[bottomColor] + ' · по сети';
      $('topAvatar').textContent = topColor === 'w' ? '♔' : '♚';
      $('topName').textContent = (opponent && opponent.name) || 'Соперник';
      $('topSub').textContent = COLOR_NAMES[topColor] + ' · по сети';
    } else {
      $('bottomAvatar').textContent = '♔';
      $('bottomName').textContent = 'Белые';
      $('bottomSub').textContent = 'первый игрок';
      $('topAvatar').textContent = '♚';
      $('topName').textContent = 'Чёрные';
      $('topSub').textContent = 'второй игрок';
    }

    $('bottomCaptured').innerHTML = capturedHTML(S.capturedBy[bottomColor]);
    $('topCaptured').innerHTML = capturedHTML(S.capturedBy[topColor]);

    const active = !S.finished && S.state ? S.state.turn : null;
    $('bottomBar').classList.toggle('active', active === bottomColor);
    $('topBar').classList.toggle('active', active === topColor);
  }

  function renderMoves() {
    movesList.replaceChildren();
    movesEmpty.classList.toggle('hidden', S.sanMoves.length > 0);
    $('moveCount').textContent = String(Math.ceil(S.sanMoves.length / 2));

    for (let i = 0; i < S.sanMoves.length; i += 2) {
      const row = document.createElement('div');
      row.className = 'move-row';

      const num = document.createElement('span');
      num.className = 'move-num';
      num.textContent = (i / 2 + 1) + '.';
      row.appendChild(num);

      const white = document.createElement('span');
      white.className = 'move-cell' + (i === S.sanMoves.length - 1 ? ' current' : '');
      white.textContent = S.sanMoves[i];
      row.appendChild(white);

      const black = document.createElement('span');
      black.className = 'move-cell' +
        (i + 1 === S.sanMoves.length - 1 ? ' current' : '') +
        (i + 1 >= S.sanMoves.length ? ' empty' : '');
      black.textContent = i + 1 < S.sanMoves.length ? S.sanMoves[i + 1] : '—';
      row.appendChild(black);

      movesList.appendChild(row);
    }
    movesEl.scrollTop = movesEl.scrollHeight;
  }

  function updateEval() {
    const diff = E.materialBalance(S.state);
    evalBadge.classList.remove('white', 'black');
    if (diff === 0) {
      evalBadge.textContent = '=';
      evalBadge.title = 'Материальное равенство';
      return;
    }
    const value = Math.abs(diff) / 100;
    const label = Number.isInteger(value) ? String(value) : value.toFixed(1);
    evalBadge.textContent = (diff > 0 ? '+' : '−') + label;
    evalBadge.classList.add(diff > 0 ? 'white' : 'black');
    evalBadge.title = diff > 0
      ? 'Белые впереди по материалу: +' + label
      : 'Чёрные впереди по материалу: −' + label;
  }

  function updateInfo() {
    $('modeInfo').textContent = MODE_NAMES[S.settings.mode];
    $('levelInfo').textContent = LEVEL_NAMES[S.settings.level] || '';
    $('levelRow').classList.toggle('hidden', S.settings.mode !== 'ai');
  }

  function renderAll() {
    renderBoard();
    renderPlayers();
    renderMoves();
    updateInfo();
    updateEval();
    updateStatusUI();
  }

  function updateStatusUI() {
    const status = S.status;
    if (!status) return;
    const aiMode = S.settings.mode === 'ai';
    const lanMode = S.settings.mode === 'lan';
    const levelName = LEVEL_NAMES[S.settings.level] || '';

    statusCard.classList.remove('check', 'over', 'thinking');
    thinkingBar.classList.toggle('show', S.thinking && !S.finished);

    if (status.over) {
      statusCard.classList.add('over');
      if (lanMode && NET.rematchPending) {
        statusTitle.textContent = 'Ожидаем реванш…';
        statusSub.textContent = 'Соперник ещё не проголосовал';
      } else if (status.type === 'checkmate') {
        statusTitle.textContent = 'Мат!';
        statusSub.textContent = 'Партия завершена';
      } else {
        statusTitle.textContent = 'Ничья';
        statusSub.textContent = 'Партия завершена';
      }
    } else if (S.promo) {
      statusTitle.textContent = 'Превращение пешки';
      statusSub.textContent = 'Выберите новую фигуру';
    } else if (aiMode && S.thinking) {
      statusCard.classList.add('thinking');
      statusTitle.textContent = 'Компьютер думает…';
      statusSub.textContent = 'Сложность: ' + levelName;
    } else {
      if (status.check) statusCard.classList.add('check');
      if (aiMode) {
        if (S.state.turn === S.playerColor) {
          statusTitle.textContent = status.check ? 'Шах! Ваш ход' : 'Ваш ход';
          statusSub.textContent = S.selected
            ? 'Выберите клетку для хода'
            : (status.check ? 'Нужно уйти от шаха' : 'Выберите фигуру');
        } else {
          statusTitle.textContent = 'Ход компьютера';
          statusSub.textContent = 'Пожалуйста, подождите';
        }
      } else if (lanMode) {
        if (!NET.open) {
          statusTitle.textContent = 'Подключение к серверу…';
          statusSub.textContent = 'Ждём восстановления связи';
        } else if (S.state.turn === S.playerColor) {
          statusTitle.textContent = (status.check ? 'Шах! ' : '') + 'Ваш ход';
          statusSub.textContent = S.selected
            ? 'Выберите клетку для хода'
            : (status.check ? 'Нужно уйти от шаха' : 'Выберите фигуру');
        } else {
          statusTitle.textContent = 'Ход соперника';
          statusSub.textContent = 'Пожалуйста, подождите';
        }
      } else {
        const side = S.state.turn === 'w' ? 'белых' : 'чёрных';
        statusTitle.textContent = (status.check ? 'Шах! ' : '') + 'Ход ' + side;
        statusSub.textContent = S.selected
          ? 'Выберите клетку для хода'
          : (status.check ? 'Нужно уйти от шаха' : 'Выберите фигуру');
      }
    }

    $('undoBtn').disabled = !canUndo();
  }

  function updateTimer() {
    const end = S.endedAt || Date.now();
    const total = Math.max(0, Math.floor((end - S.startedAt) / 1000));
    const mins = String(Math.floor(total / 60)).padStart(2, '0');
    const secs = String(total % 60).padStart(2, '0');
    const text = mins + ':' + secs;
    $('timer').textContent = text;
    $('timeInfo').textContent = text;
  }

  function updateSoundButton() {
    const btn = $('soundBtn');
    btn.textContent = S.soundOn ? '🔊' : '🔇';
    btn.title = S.soundOn ? 'Звук включён' : 'Звук выключен';
    btn.setAttribute('aria-pressed', S.soundOn ? 'true' : 'false');
  }

  // ------------------------------------------------------------- анимация хода
  function pieceRect(square) {
    const el = document.querySelector(
      '#board .sq[data-square="' + square + '"] .piece');
    return el ? el.getBoundingClientRect() : null;
  }

  function animateMove(oldRect, to) {
    if (!oldRect) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const el = document.querySelector(
      '#board .sq[data-square="' + to + '"] .piece');
    if (!el) return;
    const nextRect = el.getBoundingClientRect();
    const dx = oldRect.left - nextRect.left;
    const dy = oldRect.top - nextRect.top;
    if (!dx && !dy) return;
    el.style.transition = 'none';
    el.style.transform = 'translate(' + dx + 'px,' + dy + 'px)';
    requestAnimationFrame(() => {
      el.style.transition = 'transform 0.22s cubic-bezier(0.2, 0.8, 0.2, 1)';
      el.style.transform = 'translate(0, 0)';
    });
    setTimeout(() => {
      if (!el.isConnected) return;
      el.style.removeProperty('transition');
      el.style.removeProperty('transform');
    }, 280);
  }

  function shakeBoard() {
    boardWrap.classList.remove('shake');
    void boardWrap.offsetWidth;
    boardWrap.classList.add('shake');
    setTimeout(() => boardWrap.classList.remove('shake'), 260);
  }

  // ------------------------------------------------------------- партия
  function canUndo() {
    if (S.settings.mode === 'lan') return false;
    if (!S.snapshots.length) return false;
    if (S.settings.mode === 'ai') {
      return S.snapshots.some((snap) => snap.mover === S.playerColor);
    }
    return true;
  }

  function canInteract() {
    if (!S.state || S.finished || S.promo) return false;
    if (S.settings.mode === 'ai') {
      if (S.thinking || S.state.turn !== S.playerColor) return false;
    } else if (S.settings.mode === 'lan') {
      if (!NET.open || NET.rematchPending || S.state.turn !== S.playerColor) return false;
    }
    return true;
  }

  function stopAI() {
    S.aiToken++;
    if (S.aiTimer) {
      clearTimeout(S.aiTimer);
      S.aiTimer = null;
    }
    S.thinking = false;
  }

  function scheduleAI() {
    if (S.settings.mode !== 'ai' || S.finished) return;
    if (S.state.turn === S.playerColor || S.thinking) return;
    S.thinking = true;
    const token = ++S.aiToken;
    updateStatusUI();
    renderPlayers();
    S.aiTimer = setTimeout(() => {
      if (token !== S.aiToken || S.finished) return;
      S.aiTimer = null;
      const move = E.chooseMove(S.state, S.settings.level);
      if (token !== S.aiToken || S.finished) return;
      S.thinking = false;
      if (move) {
        performMove(move, true);
      } else {
        updateStatusUI();
        renderPlayers();
      }
    }, 340);
  }

  function performMove(move, byAI, fromRemote) {
    if (!move) return;
    const lanMode = S.settings.mode === 'lan';
    const mover = S.state.turn;
    const oldRect = pieceRect(move.from);
    const san = E.moveToSan(S.state, move);

    if (!lanMode) {
      S.snapshots.push({
        state: E.cloneState(S.state),
        sanMoves: S.sanMoves.slice(),
        capturedBy: { w: S.capturedBy.w.slice(), b: S.capturedBy.b.slice() },
        mover,
        lastMove: S.lastMove ? { from: S.lastMove.from, to: S.lastMove.to } : null,
      });
      if (S.snapshots.length > 80) S.snapshots.shift();
    }

    if (move.captured) S.capturedBy[mover].push(move.captured);

    S.state = E.applyMove(S.state, move);
    S.sanMoves.push(san);
    S.lastMove = { from: move.from, to: move.to };
    S.selected = null;
    S.promo = null;
    promoEl.classList.add('hidden');
    S.thinking = false;

    const status = E.getStatus(S.state);
    S.status = status;
    S.legal = status.legalMoves;

    if (status.over) {
      S.finished = true;
      S.endedAt = Date.now();
    }

    renderAll();
    animateMove(oldRect, move.to);
    updateTimer();

    if (lanMode) {
      if (!fromRemote) {
        netSend({
          type: 'move',
          move: {
            from: move.from,
            to: move.to,
            promotion: move.promotion || null,
            san,
          },
        });
        if (status.over) {
          netSend({ type: 'game_over', winner: status.winner || null, reason: status.type });
        }
        saveLanGame();
      }
    } else {
      saveOfflineGame();
    }

    if (status.over) {
      playSound('end');
      const resultToken = ++S.resultToken;
      setTimeout(() => {
        if (resultToken === S.resultToken && S.finished) showResult();
      }, 430);
    } else {
      if (status.check) playSound('check');
      else if (move.captured) playSound('capture');
      else playSound('move');
      if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
        scheduleAI();
      }
    }
    if (byAI) { /* ход компьютера завершён */ }
  }

  function selectSquare(idx) {
    S.selected = idx;
    renderBoard();
    updateStatusUI();
  }

  function onSquareClick(idx) {
    if (!canInteract()) return;
    const piece = S.state.board[idx];

    if (S.selected !== null) {
      if (idx === S.selected) {
        S.selected = null;
        renderBoard();
        updateStatusUI();
        return;
      }
      const candidates = S.legal.filter((m) =>
        m.from === S.selected && m.to === idx);
      if (candidates.length) {
        if (candidates.length > 1 && candidates.every((m) => m.promotion)) {
          openPromotion(S.selected, idx);
        } else {
          performMove(candidates[0], false);
        }
        return;
      }
      if (piece && E.colorOf(piece) !== S.state.turn) {
        shakeBoard();
      }
    }

    if (piece && E.colorOf(piece) === S.state.turn) {
      selectSquare(idx);
    } else {
      S.selected = null;
      renderBoard();
      updateStatusUI();
    }
  }

  // ------------------------------------------------------------- превращение
  function openPromotion(from, to) {
    S.promo = { from, to };
    const color = S.state.turn;
    promoList.replaceChildren();
    for (const type of PROMO_ORDER) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'promo-btn ' + color;
      btn.dataset.promo = type;
      btn.textContent = E.GLYPHS[type];
      btn.title = PIECE_NAMES[type];
      btn.setAttribute('aria-label', PIECE_NAMES[type]);
      btn.addEventListener('click', () => choosePromotion(type));
      promoList.appendChild(btn);
    }
    promoEl.classList.remove('hidden');
    updateStatusUI();
    const first = promoList.querySelector('button');
    if (first) first.focus({ preventScroll: true });
  }

  function choosePromotion(type) {
    if (!S.promo) return;
    const { from, to } = S.promo;
    const move = S.legal.find((m) =>
      m.from === from && m.to === to && m.promotion === type);
    S.promo = null;
    promoEl.classList.add('hidden');
    if (move) performMove(move, false);
  }

  function cancelPromotion() {
    if (!S.promo) return;
    S.promo = null;
    promoEl.classList.add('hidden');
    S.selected = null;
    renderBoard();
    updateStatusUI();
  }

  // ------------------------------------------------------------- отмена хода
  function restoreSnapshot(snap) {
    S.state = E.cloneState(snap.state);
    S.sanMoves = snap.sanMoves.slice();
    S.capturedBy = {
      w: snap.capturedBy.w.slice(),
      b: snap.capturedBy.b.slice(),
    };
    S.lastMove = snap.lastMove
      ? { from: snap.lastMove.from, to: snap.lastMove.to }
      : null;
  }

  function undo() {
    if (!canUndo()) return;
    stopAI();
    S.resultToken++;
    hideResult();
    S.promo = null;
    promoEl.classList.add('hidden');

    let snap = S.snapshots.pop();
    restoreSnapshot(snap);
    if (S.settings.mode === 'ai' && snap.mover !== S.playerColor &&
        S.snapshots.length) {
      snap = S.snapshots.pop();
      restoreSnapshot(snap);
    }

    S.finished = false;
    S.resultShown = false;
    S.endedAt = null;
    S.selected = null;
    S.status = E.getStatus(S.state);
    S.legal = S.status.legalMoves;
    renderAll();
    updateTimer();
    playSound('undo');
    saveOfflineGame();

    if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
      scheduleAI();
    }
  }

  // ------------------------------------------------------------- новая партия
  function startNewGame(settings) {
    const chosen = Object.assign({ mode: 'ai', side: 'w', level: 'medium' }, settings);
    const lanMode = chosen.mode === 'lan';
    const resolvedSide = chosen.side === 'random'
      ? (Math.random() < 0.5 ? 'w' : 'b')
      : chosen.side;

    if (!lanMode && NET.room) detachNetSession();

    stopAI();
    S.resultToken++;

    S.settings = {
      mode: lanMode ? 'lan' : (chosen.mode === 'local' ? 'local' : 'ai'),
      side: (chosen.side === 'b' || chosen.side === 'random') ? chosen.side : 'w',
      level: LEVEL_NAMES[chosen.level] ? chosen.level : 'medium',
    };
    S.playerColor = (S.settings.mode === 'ai' || lanMode) ? resolvedSide : 'w';
    S.flipped = (S.settings.mode === 'ai' || lanMode) && S.playerColor === 'b';
    if (lanMode) {
      NET.lanGame = true;
      NET.rematchPending = false;
    }

    S.state = E.initialState();
    S.selected = null;
    S.lastMove = null;
    S.sanMoves = [];
    S.capturedBy = { w: [], b: [] };
    S.snapshots = [];
    S.promo = null;
    S.finished = false;
    S.resultShown = false;
    S.startedAt = Date.now();
    S.endedAt = null;

    promoEl.classList.add('hidden');
    newModal.classList.add('hidden');
    hideResult();

    S.status = E.getStatus(S.state);
    S.legal = S.status.legalMoves;
    renderAll();
    updateTimer();
    updateNetBadge();

    if (lanMode) {
      saveLanGame();
    } else {
      saveOfflineGame();
    }

    if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
      scheduleAI();
    }
  }

  // ------------------------------------------------------------- сохранение
  function storeGet(kind, key) {
    if (kind === 'local' && window.GamesAccount) return window.GamesAccount.storageGet(key);
    try {
      return (kind === 'local' ? localStorage : sessionStorage).getItem(key);
    } catch (_) {
      return null;
    }
  }

  function storeSet(kind, key, value) {
    if (kind === 'local' && window.GamesAccount) {
      return window.GamesAccount.storageSet(key, value);
    }
    try {
      (kind === 'local' ? localStorage : sessionStorage).setItem(key, value);
      return true;
    } catch (_) {
      return false;
    }
  }

  function storeRemove(kind, key) {
    if (kind === 'local' && window.GamesAccount) {
      window.GamesAccount.storageRemove(key);
      return;
    }
    try {
      (kind === 'local' ? localStorage : sessionStorage).removeItem(key);
    } catch (_) { /* ignore */ }
  }

  function isLanMode() {
    return S.settings.mode === 'lan';
  }

  function normalizeSavedState(raw) {
    if (!raw || typeof raw !== 'object') return null;
    if (!Array.isArray(raw.board) || raw.board.length !== 64) return null;
    if (raw.turn !== 'w' && raw.turn !== 'b') return null;
    const board = [];
    for (const piece of raw.board) {
      if (piece !== null && (typeof piece !== 'string' || piece.length !== 1)) return null;
      board.push(piece);
    }
    const castling = raw.castling && typeof raw.castling === 'object' ? raw.castling : {};
    const state = {
      board,
      turn: raw.turn,
      castling: {
        wK: Boolean(castling.wK), wQ: Boolean(castling.wQ),
        bK: Boolean(castling.bK), bQ: Boolean(castling.bQ),
      },
      ep: Number.isInteger(raw.ep) && raw.ep >= 0 && raw.ep < 64 ? raw.ep : null,
      halfmove: Number.isFinite(raw.halfmove) ? Math.max(0, Math.floor(raw.halfmove)) : 0,
      fullmove: Number.isFinite(raw.fullmove) ? Math.max(1, Math.floor(raw.fullmove)) : 1,
      history: Array.isArray(raw.history) ? raw.history.filter((h) => typeof h === 'string') : [],
    };
    try {
      if (!state.history.length) state.history.push(E.positionKey(state));
    } catch (_) { return null; }
    return state;
  }

  function saveOfflineGame() {
    if (isLanMode() || !S.state || !S.status) return;
    if (S.settings.mode !== 'ai' && S.settings.mode !== 'local') return;
    try {
      const data = {
        v: 1,
        settings: {
          mode: S.settings.mode,
          side: S.settings.side,
          level: S.settings.level,
        },
        playerColor: S.playerColor,
        flipped: S.flipped,
        state: S.state,
        sanMoves: S.sanMoves.slice(-400),
        capturedBy: { w: S.capturedBy.w.slice(), b: S.capturedBy.b.slice() },
        snapshots: S.snapshots.slice(-40),
        lastMove: S.lastMove ? { from: S.lastMove.from, to: S.lastMove.to } : null,
        startedAt: S.startedAt,
        endedAt: S.endedAt,
        finished: S.finished,
      };
      storeSet('local', OFFLINE_SAVE_KEY, JSON.stringify(data));
      if (window.GamesAccount) window.GamesAccount.queueGameSave('chess');
    } catch (_) { /* сохранение не должно ломать игру */ }
  }

  function loadOfflineGame() {
    const raw = storeGet('local', OFFLINE_SAVE_KEY);
    if (!raw) return false;
    try {
      const data = JSON.parse(raw);
      if (!data || data.v !== 1 || !data.settings) return false;
      const mode = data.settings.mode;
      if (mode !== 'ai' && mode !== 'local') return false;
      const state = normalizeSavedState(data.state);
      if (!state) return false;
      const status = E.getStatus(state);
      if (!status) return false;

      S.settings = {
        mode,
        side: (data.settings.side === 'b' || data.settings.side === 'random') ? data.settings.side : 'w',
        level: LEVEL_NAMES[data.settings.level] ? data.settings.level : 'medium',
      };
      S.playerColor = mode === 'ai' && data.playerColor === 'b' ? 'b' : 'w';
      S.flipped = mode === 'ai' && S.playerColor === 'b';
      S.state = state;
      S.sanMoves = Array.isArray(data.sanMoves) ? data.sanMoves.filter((m) => typeof m === 'string') : [];
      S.capturedBy = {
        w: Array.isArray(data.capturedBy && data.capturedBy.w) ? data.capturedBy.w.slice() : [],
        b: Array.isArray(data.capturedBy && data.capturedBy.b) ? data.capturedBy.b.slice() : [],
      };
      S.snapshots = [];
      if (Array.isArray(data.snapshots)) {
        for (const snap of data.snapshots.slice(-60)) {
          if (!snap || typeof snap !== 'object') continue;
          const snapState = normalizeSavedState(snap.state);
          if (!snapState) continue;
          S.snapshots.push({
            state: snapState,
            sanMoves: Array.isArray(snap.sanMoves) ? snap.sanMoves.slice() : [],
            capturedBy: {
              w: Array.isArray(snap.capturedBy && snap.capturedBy.w) ? snap.capturedBy.w.slice() : [],
              b: Array.isArray(snap.capturedBy && snap.capturedBy.b) ? snap.capturedBy.b.slice() : [],
            },
            mover: snap.mover === 'b' ? 'b' : 'w',
            lastMove: snap.lastMove && Number.isInteger(snap.lastMove.from) && Number.isInteger(snap.lastMove.to)
              ? { from: snap.lastMove.from, to: snap.lastMove.to } : null,
          });
        }
      }
      S.lastMove = data.lastMove && Number.isInteger(data.lastMove.from) && Number.isInteger(data.lastMove.to)
        ? { from: data.lastMove.from, to: data.lastMove.to } : null;
      S.startedAt = Number.isFinite(data.startedAt) && data.startedAt > 0
        ? Math.min(data.startedAt, Date.now()) : Date.now();
      S.endedAt = Number.isFinite(data.endedAt) ? data.endedAt : null;
      S.finished = Boolean(data.finished && status.over);
      if (S.finished && !S.endedAt) S.endedAt = Date.now();
      S.selected = null;
      S.promo = null;
      S.thinking = false;
      S.resultShown = false;
      S.status = status;
      S.legal = status.legalMoves;
      promoEl.classList.add('hidden');
      newModal.classList.add('hidden');
      hideResult();
      renderAll();
      updateTimer();
      updateNetBadge();
      if (S.finished) {
        setTimeout(() => {
          if (S.finished && !isLanMode()) showResult();
        }, 360);
      } else if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
        scheduleAI();
      }
      return true;
    } catch (_) {
      storeRemove('local', OFFLINE_SAVE_KEY);
      if (window.GamesAccount) window.GamesAccount.queueGameSave('chess');
      return false;
    }
  }

  function saveLanGame() {
    if (!isLanMode() || !S.state || !NET.code || !NET.room) return;
    try {
      const data = {
        v: 1,
        code: NET.code,
        gameId: Number.isFinite(NET.gameId) && NET.gameId ? NET.gameId : (NET.room.gameId || 0),
        playerColor: S.playerColor,
        flipped: S.flipped,
        state: S.state,
        sanMoves: S.sanMoves.slice(-400),
        capturedBy: { w: S.capturedBy.w.slice(), b: S.capturedBy.b.slice() },
        lastMove: S.lastMove ? { from: S.lastMove.from, to: S.lastMove.to } : null,
        startedAt: S.startedAt,
        endedAt: S.endedAt,
        finished: S.finished,
      };
      storeSet('session', LAN_GAME_KEY, JSON.stringify(data));
    } catch (_) { /* ignore */ }
  }

  function loadLanGame(room) {
    if (!room || !room.code) return false;
    const raw = storeGet('session', LAN_GAME_KEY);
    if (!raw) return false;
    try {
      const data = JSON.parse(raw);
      if (!data || data.v !== 1 || data.code !== room.code) return false;
      if (Number(data.gameId || 0) !== Number(room.gameId || 0)) return false;
      const me = (room.players || []).find((p) => p.id === NET.playerId);
      const color = me && (me.color === 'b' || me.color === 'w') ? me.color : data.playerColor;
      if (color !== 'w' && color !== 'b') return false;
      if (data.playerColor && data.playerColor !== color) return false;
      const state = normalizeSavedState(data.state);
      if (!state) return false;
      const status = E.getStatus(state);
      if (!status) return false;
      S.settings = { mode: 'lan', side: color, level: 'medium' };
      S.playerColor = color;
      S.flipped = color === 'b';
      S.state = state;
      S.sanMoves = Array.isArray(data.sanMoves) ? data.sanMoves.filter((m) => typeof m === 'string') : [];
      S.capturedBy = {
        w: Array.isArray(data.capturedBy && data.capturedBy.w) ? data.capturedBy.w.slice() : [],
        b: Array.isArray(data.capturedBy && data.capturedBy.b) ? data.capturedBy.b.slice() : [],
      };
      S.snapshots = [];
      S.lastMove = data.lastMove && Number.isInteger(data.lastMove.from) && Number.isInteger(data.lastMove.to)
        ? { from: data.lastMove.from, to: data.lastMove.to } : null;
      S.startedAt = Number.isFinite(data.startedAt) && data.startedAt > 0
        ? Math.min(data.startedAt, Date.now()) : Date.now();
      S.endedAt = Number.isFinite(data.endedAt) ? data.endedAt : null;
      S.finished = Boolean(data.finished && status.over);
      if (S.finished && !S.endedAt) S.endedAt = Date.now();
      S.selected = null;
      S.promo = null;
      S.thinking = false;
      S.resultShown = false;
      S.status = status;
      S.legal = status.legalMoves;
      NET.lanGame = true;
      NET.gameId = Number(room.gameId || 0);
      NET.rematchPending = Boolean(me && (room.rematchVotes || []).includes(me.id));
      promoEl.classList.add('hidden');
      hideResult();
      renderAll();
      updateTimer();
      updateNetBadge();
      if (S.finished) {
        setTimeout(() => {
          if (S.finished && isLanMode() && NET.lanGame) showResult();
        }, 300);
      }
      return true;
    } catch (_) {
      storeRemove('session', LAN_GAME_KEY);
      return false;
    }
  }

  // ------------------------------------------------------------- сеть
  function netSetConn(kind, text) {
    const box = $('lanConn');
    const label = $('lanConnText');
    if (box) {
      box.classList.toggle('online', kind === 'online');
      box.classList.toggle('offline', kind === 'offline');
    }
    if (label) label.textContent = text;
  }

  function showLanError(text) {
    const el = $('lanError');
    if (el) el.textContent = text || '';
  }

  function updateNetBadge() {
    if (!lanBadge) return;
    const active = Boolean(NET.room && NET.code);
    lanBadge.classList.toggle('hidden', !active);
    if (active) {
      const mark = NET.lanGame ? (S.playerColor === 'w' ? '♔' : '♚') : '…';
      lanBadge.textContent = '🌐 ' + NET.code + ' · ' + mark;
    }
    if (lanBtn) lanBtn.classList.toggle('hidden', active && NET.lanGame);
  }

  function storeLanSession() {
    if (!NET.token || !NET.code) return;
    storeSet('session', LAN_SESSION_KEY, JSON.stringify({ token: NET.token, code: NET.code }));
  }

  function clearLanSession() {
    storeRemove('session', LAN_SESSION_KEY);
  }

  function clearLanGameSave() {
    storeRemove('session', LAN_GAME_KEY);
  }

  function readLanSession() {
    const raw = storeGet('session', LAN_SESSION_KEY);
    if (!raw) return null;
    try {
      const data = JSON.parse(raw);
      if (!data || typeof data.token !== 'string' || typeof data.code !== 'string') return null;
      return { token: data.token, code: data.code };
    } catch (_) {
      return null;
    }
  }

  function chessWsUrl() {
    const basePath = location.pathname.replace(/[^/]*$/, '');
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return proto + '//' + location.host + basePath + 'ws';
  }

  function netSend(payload) {
    if (!NET.ws || !NET.open || NET.ws.readyState !== WebSocket.OPEN) return false;
    try {
      const account = window.GamesAccount;
      if (account && account.isLoggedIn()) {
        payload = Object.assign({}, payload, { authToken: account.getAuthToken() });
      }
      NET.ws.send(JSON.stringify(payload));
      return true;
    } catch (_) {
      return false;
    }
  }

  function startNetPing() {
    stopNetPing();
    NET.pingTimer = setInterval(() => {
      if (NET.open) netSend({ type: 'ping', t: performance.now() });
    }, 6000);
  }

  function stopNetPing() {
    if (NET.pingTimer) {
      clearInterval(NET.pingTimer);
      NET.pingTimer = null;
    }
  }

  function scheduleNetReconnect() {
    if (NET.reconnectTimer) return;
    const delay = Math.min(1200 + NET.attempts * 500, 5000);
    NET.attempts += 1;
    NET.reconnectTimer = setTimeout(() => {
      NET.reconnectTimer = null;
      connectNet();
    }, delay);
  }

  function connectNet() {
    if (NET.open || NET.connecting) return;
    if (typeof WebSocket === 'undefined') {
      netSetConn('offline', 'Браузер не поддерживает WebSocket');
      return;
    }
    NET.connecting = true;
    NET.intentionalClose = false;
    netSetConn('', 'Подключение к серверу…');
    let ws;
    try {
      ws = new WebSocket(chessWsUrl());
    } catch (_) {
      NET.connecting = false;
      netSetConn('offline', 'Нет связи с сервером');
      if (!lanModal.classList.contains('hidden') || NET.room) scheduleNetReconnect();
      return;
    }
    NET.ws = ws;
    ws.onopen = () => {
      if (NET.ws !== ws) return;
      NET.connecting = false;
      NET.open = true;
      NET.attempts = 0;
      netSetConn('online', 'Сервер онлайн');
      if (NET.token && NET.code) netSend({ type: 'hello', token: NET.token, room: NET.code });
      const queued = NET.queued;
      NET.queued = null;
      if (queued) {
        try { queued(); } catch (_) { /* ignore */ }
      } else if (!NET.code) {
        netSend({ type: 'list' });
      }
      startNetPing();
      updateLanUI();
      if (isLanMode()) updateStatusUI();
    };
    ws.onmessage = (event) => {
      if (NET.ws !== ws) return;
      try {
        const message = JSON.parse(event.data);
        if (message && typeof message === 'object') handleNetMessage(message);
      } catch (_) { /* ignore malformed */ }
    };
    ws.onclose = () => {
      if (NET.ws !== ws) return;
      NET.ws = null;
      NET.open = false;
      NET.connecting = false;
      stopNetPing();
      netSetConn('offline', 'Нет связи с сервером — переподключаемся…');
      updateLanUI();
      if (isLanMode()) updateStatusUI();
      if (!NET.intentionalClose && (NET.room || !lanModal.classList.contains('hidden'))) {
        scheduleNetReconnect();
      }
    };
    ws.onerror = () => { /* onclose обработает переподключение */ };
  }

  function runNetAction(action) {
    if (NET.open) {
      action();
    } else {
      NET.queued = action;
      connectNet();
    }
  }

  function refreshNetRooms() {
    runNetAction(() => netSend({ type: 'list' }));
  }

  function roomStatusLabel(room) {
    if (room.phase === 'playing') return 'идёт партия';
    if (room.phase === 'finished') return 'партия завершена';
    if (room.players >= room.maxPlayers) return 'заполнена';
    return 'ожидает игроков';
  }

  function renderLanRooms() {
    const box = $('lanRooms');
    if (!box) return;
    const rooms = Array.isArray(NET.rooms) ? NET.rooms : [];
    if (!rooms.length) {
      const empty = document.createElement('div');
      empty.className = 'lan-empty';
      empty.textContent = 'Пока нет открытых комнат — создайте первую!';
      box.replaceChildren(empty);
      return;
    }
    const frag = document.createDocumentFragment();
    for (const room of rooms) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lan-room-item';
      btn.disabled = !NET.open || !room.joinable || Boolean(NET.room);
      btn.dataset.code = room.code;

      const code = document.createElement('span');
      code.className = 'lan-room-code';
      code.textContent = room.code;
      btn.appendChild(code);

      const meta = document.createElement('span');
      meta.className = 'lan-room-meta';
      const strong = document.createElement('strong');
      strong.textContent = room.name || 'Комната';
      const sub = document.createElement('span');
      sub.textContent = 'Игроков: ' + room.players + '/' + room.maxPlayers + ' · ' + roomStatusLabel(room);
      meta.appendChild(strong);
      meta.appendChild(sub);
      btn.appendChild(meta);

      const play = document.createElement('span');
      play.className = 'lan-room-play';
      play.textContent = room.joinable ? 'Войти →' : (room.phase === 'playing' ? 'Идёт игра' : 'Недоступна');
      btn.appendChild(play);
      btn.addEventListener('click', () => {
        sfxClick();
        netJoinRoom(room.code);
      });
      frag.appendChild(btn);
    }
    box.replaceChildren(frag);
  }

  function sfxClick() {
    unlockAudio();
    playSound('undo');
  }

  function renderLanLobby() {
    if (!lanHome || !lanLobby) return;
    const room = NET.room;
    lanHome.classList.toggle('hidden', Boolean(room));
    lanLobby.classList.toggle('hidden', !room);
    const readyBtn = $('lanReadyBtn');
    const startBtn = $('lanStartBtn');
    const rematchBtn = $('lanRematchBtn');
    if (!room) return;

    $('lanCodeShow').textContent = room.code || '----';
    $('lanRoomShow').textContent = (room.name || 'Комната') +
      ' · Игроков: ' + (room.players ? room.players.length : 0) + '/' + (room.maxPlayers || 2);

    const players = Array.isArray(room.players) ? room.players : [];
    const me = players.find((p) => p.id === NET.playerId) || null;
    const box = $('lanPlayers');
    const frag = document.createDocumentFragment();
    for (const player of players) {
      const row = document.createElement('div');
      row.className = 'lan-player' + (player.id === NET.playerId ? ' me' : '');
      const avatar = document.createElement('span');
      avatar.className = 'lan-player-avatar';
      avatar.textContent = player.color === 'w' ? '♔' : (player.color === 'b' ? '♚' : '♟');
      row.appendChild(avatar);
      const info = document.createElement('span');
      info.className = 'lan-player-info';
      const strong = document.createElement('strong');
      strong.textContent = player.name + (player.id === NET.playerId ? ' (вы)' : '');
      const sub = document.createElement('span');
      sub.textContent = player.color
        ? (COLOR_NAMES[player.color] || player.color)
        : 'цвет определится при старте';
      info.appendChild(strong);
      info.appendChild(sub);
      row.appendChild(info);
      const tags = document.createElement('span');
      tags.className = 'lan-player-tags';
      if (player.host) {
        const t = document.createElement('span'); t.className = 'lan-tag'; t.textContent = 'хозяин'; tags.appendChild(t);
      }
      if (!player.connected) {
        const t = document.createElement('span'); t.className = 'lan-tag offline'; t.textContent = 'нет связи'; tags.appendChild(t);
      } else if (room.phase === 'lobby') {
        const t = document.createElement('span');
        t.className = 'lan-tag ' + (player.ready ? 'ready' : 'wait');
        t.textContent = player.ready ? 'готов' : 'не готов';
        tags.appendChild(t);
      }
      row.appendChild(tags);
      frag.appendChild(row);
    }
    if (!players.length) {
      const empty = document.createElement('div');
      empty.className = 'lan-empty';
      empty.textContent = 'В комнате пока никого нет.';
      frag.appendChild(empty);
    }
    box.replaceChildren(frag);

    const allReady = players.length === 2 && players.every((p) => p.ready && p.connected);
    const ready = Boolean(me && me.ready);
    readyBtn.hidden = room.phase !== 'lobby';
    readyBtn.textContent = ready ? 'Отменить готовность' : 'Готов';
    readyBtn.classList.toggle('accent', !ready);
    readyBtn.disabled = !NET.open || room.phase !== 'lobby';

    startBtn.hidden = !(me && me.host && room.phase === 'lobby');
    startBtn.disabled = !NET.open || !allReady || players.length < 2;

    const voted = Boolean(me && (room.rematchVotes || []).includes(me.id));
    rematchBtn.hidden = room.phase !== 'finished';
    rematchBtn.disabled = !NET.open || players.length < 2 || voted;
    rematchBtn.textContent = voted ? 'Ждём соперника…' : 'Реванш';

    const note = $('lanNote');
    if (room.phase === 'lobby') {
      if (players.length < 2) {
        note.textContent = 'Ожидаем второго игрока. Поделитесь кодом ' + room.code +
          ' или скопируйте ссылку-приглашение.';
      } else if (!allReady) {
        note.textContent = 'Оба игрока должны нажать «Готов», после чего хозяин комнаты начнёт партию.';
      } else if (me && me.host) {
        note.textContent = 'Все готовы — нажмите «Начать партию».';
      } else {
        note.textContent = 'Все готовы — хозяин комнаты начинает партию.';
      }
    } else if (room.phase === 'playing') {
      if (isLanMode() && NET.lanGame && NET.gameId === room.gameId) {
        note.textContent = 'Партия идёт. Ваш цвет: ' + (COLOR_NAMES[S.playerColor] || '') + '.';
      } else {
        note.textContent = 'Партия уже идёт. Дождитесь её окончания или выйдите из комнаты, чтобы освободить место.';
      }
    } else if (room.phase === 'finished') {
      if (voted) note.textContent = 'Вы проголосовали за реванш. Ждём соперника…';
      else note.textContent = 'Партия завершена. Нажмите «Реванш», чтобы сыграть ещё раз (цвета поменяются).';
    } else {
      note.textContent = '';
    }
  }

  function updateLanUI() {
    const createBtn = $('lanCreateBtn');
    const joinBtn = $('lanJoinBtn');
    const refreshBtn = $('lanRefreshBtn');
    if (createBtn) createBtn.disabled = !NET.open;
    if (joinBtn) joinBtn.disabled = !NET.open;
    if (refreshBtn) refreshBtn.disabled = !NET.open;
    renderLanRooms();
    renderLanLobby();
    updateNetBadge();
  }

  function openLanModal() {
    if (!lanModal) return;
    lanModal.classList.remove('hidden');
    lanModal.setAttribute('aria-hidden', 'false');
    showLanError('');
    const nameInput = $('lanName');
    if (nameInput && !nameInput.value) {
      nameInput.value = NET.playerName || storeGet('local', NET_NAME_KEY) || '';
    }
    updateLanUI();
    if (!NET.open) connectNet();
    else refreshNetRooms();
    if (!NET.room) {
      setTimeout(() => {
        if (!lanModal.classList.contains('hidden') && !NET.room && nameInput) {
          nameInput.focus({ preventScroll: true });
        }
      }, 0);
    }
  }

  function closeLanModal() {
    if (!lanModal) return;
    lanModal.classList.add('hidden');
    lanModal.setAttribute('aria-hidden', 'true');
  }

  function rememberNetName() {
    const el = $('lanName');
    const name = accountName() || (((el && el.value) || NET.playerName || 'Игрок').trim().slice(0, 24) || 'Игрок');
    NET.playerName = name;
    if (el) el.value = name;
    if (!accountName()) storeSet('local', NET_NAME_KEY, name);
    return name;
  }

  function netCreateRoom() {
    showLanError('');
    if (!NET.open) {
      showLanError('Подключение к серверу… Попробуйте ещё раз через секунду.');
      connectNet();
      return;
    }
    sfxClick();
    const name = rememberNetName();
    const roomNameInput = $('lanRoomName');
    const roomName = ((roomNameInput && roomNameInput.value) || '').trim().slice(0, 24);
    netSend({ type: 'create', name, roomName });
  }

  function netJoinRoom(rawCode) {
    showLanError('');
    const code = String(rawCode || '').trim().toUpperCase();
    if (code.length !== 4) {
      showLanError('Код комнаты состоит из 4 символов.');
      return;
    }
    if (!NET.open) {
      showLanError('Подключение к серверу… Попробуйте ещё раз через секунду.');
      connectNet();
      return;
    }
    sfxClick();
    const name = rememberNetName();
    netSend({ type: 'join', code, name });
  }

  function detachNetSession() {
    if (NET.room && NET.open) netSend({ type: 'leave' });
    NET.room = null;
    NET.code = null;
    NET.token = null;
    NET.playerId = null;
    NET.lanGame = false;
    NET.rematchPending = false;
    NET.gameId = 0;
    clearLanSession();
    clearLanGameSave();
    updateNetBadge();
    updateLanUI();
  }

  function leaveLanRoom(openHome) {
    const wasLan = isLanMode() || NET.lanGame;
    if (NET.room && NET.open) netSend({ type: 'leave' });
    NET.room = null;
    NET.code = null;
    NET.token = null;
    NET.playerId = null;
    NET.lanGame = false;
    NET.rematchPending = false;
    NET.gameId = 0;
    clearLanSession();
    clearLanGameSave();
    showLanError('');
    if (wasLan) {
      startNewGame({ mode: 'ai', side: 'w', level: 'medium' });
    }
    updateNetBadge();
    updateLanUI();
    if (openHome) openLanModal();
  }

  function netToggleReady() {
    if (!NET.room || NET.room.phase !== 'lobby' || !NET.open) return;
    const me = (NET.room.players || []).find((p) => p.id === NET.playerId);
    sfxClick();
    netSend({ type: 'ready', ready: !(me && me.ready) });
  }

  function netStartGame() {
    if (!NET.open || !NET.room) return;
    sfxClick();
    showLanError('');
    netSend({ type: 'start' });
  }

  function netVoteRematch() {
    if (!NET.open || !NET.room) {
      showLanError('Нет связи с сервером.');
      return;
    }
    sfxClick();
    netSend({ type: 'rematch' });
    NET.rematchPending = true;
    hideResult();
    updateStatusUI();
    updateLanUI();
  }

  function copyLanInvite() {
    if (!NET.code) return;
    const url = location.origin + location.pathname + '?room=' + encodeURIComponent(NET.code);
    const done = () => {
      const btn = $('lanCopyBtn');
      if (!btn) return;
      btn.textContent = 'Ссылка скопирована';
      setTimeout(() => { if (btn) btn.textContent = 'Скопировать ссылку'; }, 1600);
    };
    const fallback = () => {
      try {
        const ta = document.createElement('textarea');
        ta.value = url;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
        done();
      } catch (_) {
        showLanError('Ссылка: ' + url);
      }
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(done, fallback);
    } else {
      fallback();
    }
  }

  function onNetJoined(message) {
    const room = message.room;
    if (!room || !message.code) return;
    NET.room = room;
    NET.code = message.code;
    NET.token = message.token;
    NET.playerId = message.playerId;
    const me = (room.players || []).find((p) => p.id === message.playerId);
    if (me && me.name) {
      NET.playerName = me.name;
      const nameInput = $('lanName');
      if (nameInput) nameInput.value = me.name;
    }
    storeLanSession();
    if (room.phase === 'playing') {
      if (isLanMode() && NET.lanGame && S.state && Number(room.gameId) === Number(NET.gameId)) {
        NET.rematchPending = false;
        updateLanUI();
        return;
      }
      if (loadLanGame(room)) {
        closeLanModal();
        updateLanUI();
        return;
      }
      NET.lanGame = false;
      updateLanUI();
      showLanError('Партия уже идёт. Дождитесь окончания или выйдите из комнаты.');
      return;
    }
    if (room.phase === 'finished') {
      if (isLanMode() && NET.lanGame && S.finished && Number(room.gameId) === Number(NET.gameId)) {
        updateLanUI();
        return;
      }
      if (loadLanGame(room)) {
        updateLanUI();
        return;
      }
    }
    NET.lanGame = false;
    NET.rematchPending = false;
    updateLanUI();
  }

  function onNetRoom(room) {
    if (!room) return;
    const prev = NET.room;
    if (room.code === NET.code || NET.code === null) {
      NET.room = room;
    } else {
      return;
    }
    if (prev && prev.phase === 'playing' && room.phase === 'lobby' &&
        (NET.lanGame || isLanMode())) {
      NET.lanGame = false;
      NET.rematchPending = false;
      clearLanGameSave();
      startNewGame({ mode: 'ai', side: 'w', level: 'medium' });
      updateLanUI();
      openLanModal();
      showLanError('Соперник покинул комнату — партия остановлена.');
      return;
    }
    const me = (room.players || []).find((p) => p.id === NET.playerId);
    if (room.phase === 'finished') {
      NET.rematchPending = Boolean(me && (room.rematchVotes || []).includes(me.id));
    } else if (NET.lanGame) {
      NET.rematchPending = false;
    }
    if (room.code === NET.code && isLanMode() && NET.lanGame) {
      renderPlayers();
      if (S.finished) updateStatusUI();
    }
    updateLanUI();
  }

  function onNetGameStart(message) {
    if (!message || !Array.isArray(message.players)) return;
    const me = message.players.find((p) => p.id === NET.playerId) ||
      message.players.find((p) => p.name === NET.playerName);
    const color = me && me.color === 'b' ? 'b' : 'w';
    NET.gameId = Number(message.gameId || 0);
    NET.rematchPending = false;
    if (NET.room) {
      NET.room.phase = 'playing';
      NET.room.gameId = NET.gameId;
    }
    startNewGame({ mode: 'lan', side: color, level: 'medium' });
    saveLanGame();
    closeLanModal();
    updateLanUI();
  }

  function onNetMove(message) {
    if (!isLanMode() || !S.state || !S.status || S.finished) return;
    const move = message && message.move;
    if (!move || !Number.isInteger(move.from) || !Number.isInteger(move.to)) return;
    const wantedPromo = move.promotion ? String(move.promotion).toUpperCase() : null;
    const candidates = S.legal.filter((m) => {
      if (m.from !== move.from || m.to !== move.to) return false;
      const promo = m.promotion ? String(m.promotion).toUpperCase() : null;
      return promo === wantedPromo;
    });
    if (!candidates.length) {
      showLanError('Получен невозможный ход. Возможно, позиции разошлись.');
      return;
    }
    performMove(candidates[0], 'remote', true);
  }

  function handleNetMessage(message) {
    switch (message.type) {
      case 'rooms':
        NET.rooms = Array.isArray(message.rooms) ? message.rooms : [];
        renderLanRooms();
        break;
      case 'hello_ok':
        NET.rooms = Array.isArray(message.rooms) ? message.rooms : [];
        if (!NET.room && NET.code && NET.token) {
          NET.code = null;
          NET.token = null;
          clearLanSession();
        }
        renderLanRooms();
        break;
      case 'joined':
        onNetJoined(message);
        break;
      case 'room':
        onNetRoom(message.room);
        break;
      case 'game_start':
        onNetGameStart(message);
        break;
      case 'move':
        onNetMove(message);
        break;
      case 'left':
        NET.room = null;
        NET.code = null;
        NET.token = null;
        NET.playerId = null;
        NET.lanGame = false;
        NET.rematchPending = false;
        NET.gameId = 0;
        clearLanSession();
        clearLanGameSave();
        if (isLanMode()) startNewGame({ mode: 'ai', side: 'w', level: 'medium' });
        updateNetBadge();
        updateLanUI();
        break;
      case 'error':
        showLanError(message.message || 'Неизвестная ошибка сервера.');
        if (isLanMode() && !NET.room) updateStatusUI();
        break;
      case 'pong':
        break;
      default:
        break;
    }
  }

  // ------------------------------------------------------------- результат
  function hideResult() {
    resultModal.classList.add('hidden');
    resultModal.setAttribute('aria-hidden', 'true');
    S.resultShown = false;
  }

  function showResult() {
    if (!S.finished || !S.status || !S.status.over) return;
    if (S.resultShown) return;
    S.resultShown = true;

    const status = S.status;
    const aiMode = S.settings.mode === 'ai';
    const lanMode = S.settings.mode === 'lan';
    let title = 'Партия завершена';
    let text = '';
    let eyebrow = 'Партия завершена';
    let icon = '♛';

    if (status.type === 'checkmate') {
      eyebrow = 'Мат';
      icon = '♛';
      if (aiMode) {
        const win = status.winner === S.playerColor;
        title = win ? 'Мат! Вы победили' : 'Мат! Победил компьютер';
        text = win
          ? 'Отличная партия — король соперника не спасся.'
          : 'В этот раз сильнее оказался компьютер. Попробуйте взять реванш!';
        icon = win ? '♛' : '♚';
      } else if (lanMode) {
        const win = status.winner === S.playerColor;
        title = win ? 'Мат! Вы победили' : 'Мат! Победил соперник';
        text = win
          ? 'Отличная партия по сети — король соперника не спасся.'
          : 'В этот раз сильнее оказался соперник. Возьмите реванш!';
        icon = win ? '♛' : '♚';
      } else {
        const sideName = status.winner === 'w' ? 'белые' : 'чёрные';
        title = 'Мат! Победа: ' + sideName;
        text = status.winner === 'w'
          ? 'Белые поставили мат чёрному королю.'
          : 'Чёрные поставили мат белому королю.';
        icon = status.winner === 'w' ? '♔' : '♚';
      }
    } else if (status.type === 'stalemate') {
      eyebrow = 'Ничья';
      title = 'Ничья: пат';
      text = 'У соперника нет допустимых ходов, но его король не находится под шахом.';
      icon = '🤝';
    } else if (status.type === 'draw-fifty') {
      eyebrow = 'Ничья';
      title = 'Ничья: 50 ходов';
      text = '50 ходов подряд не было взятий и движения пешек.';
      icon = '🤝';
    } else if (status.type === 'draw-threefold') {
      eyebrow = 'Ничья';
      title = 'Ничья: повторение';
      text = 'Одна и та же позиция возникла три раза.';
      icon = '🤝';
    } else if (status.type === 'draw-material') {
      eyebrow = 'Ничья';
      title = 'Ничья: мало фигур';
      text = 'Для постановки мата на доске недостаточно материала.';
      icon = '🤝';
    }

    $('resultEyebrow').textContent = eyebrow;
    $('resultTitle').textContent = title;
    $('resultText').textContent = text;
    $('resultIcon').textContent = icon;
    $('resultStats').textContent =
      'Ходов: ' + Math.ceil(S.sanMoves.length / 2) +
      ' · Время: ' + formatTime((S.endedAt || Date.now()) - S.startedAt) +
      (lanMode && NET.code ? ' · Комната ' + NET.code : '');
    $('rematchBtn').textContent = lanMode ? 'Реванш по сети' : 'Реванш';
    $('settingsBtn').textContent = lanMode ? 'Выйти из комнаты' : 'Настройки';

    resultModal.classList.remove('hidden');
    resultModal.setAttribute('aria-hidden', 'false');
    $('rematchBtn').focus({ preventScroll: true });
  }

  function formatTime(ms) {
    const total = Math.max(0, Math.floor(ms / 1000));
    return String(Math.floor(total / 60)).padStart(2, '0') + ':' +
      String(total % 60).padStart(2, '0');
  }

  // ------------------------------------------------------------- настройки
  function syncNewModal() {
    const buttons = newModal.querySelectorAll('[data-group]');
    buttons.forEach((btn) => {
      const group = btn.dataset.group;
      btn.classList.toggle('active', S.pending[group] === btn.dataset.value);
    });
    const isLocal = S.pending.mode === 'local';
    $('sideField').classList.toggle('hidden', isLocal);
    $('levelField').classList.toggle('hidden', isLocal);
    $('localNote').classList.toggle('show', isLocal);
  }

  function openNewModal() {
    S.pending = Object.assign({}, S.settings);
    syncNewModal();
    resultModal.classList.add('hidden');
    resultModal.setAttribute('aria-hidden', 'true');
    newModal.classList.remove('hidden');
    newModal.setAttribute('aria-hidden', 'false');
    $('startBtn').focus({ preventScroll: true });
  }

  function closeNewModal() {
    newModal.classList.add('hidden');
    newModal.setAttribute('aria-hidden', 'true');
  }

  // ------------------------------------------------------------- события
  function bindEvents() {
    boardEl.addEventListener('click', (event) => {
      const sq = event.target.closest('.sq');
      if (!sq) return;
      onSquareClick(Number(sq.dataset.square));
    });

    promoEl.addEventListener('click', (event) => {
      if (event.target === promoEl) cancelPromotion();
    });

    $('newBtn').addEventListener('click', openNewModal);
    $('newClose').addEventListener('click', closeNewModal);
    newModal.addEventListener('click', (event) => {
      if (event.target === newModal) closeNewModal();
    });

    newModal.addEventListener('click', (event) => {
      const btn = event.target.closest('button[data-group]');
      if (!btn) return;
      S.pending[btn.dataset.group] = btn.dataset.value;
      syncNewModal();
    });

    $('startBtn').addEventListener('click', () => {
      const chosen = Object.assign({}, S.pending);
      closeNewModal();
      startNewGame(chosen);
    });

    $('undoBtn').addEventListener('click', undo);
    $('soundBtn').addEventListener('click', () => {
      S.soundOn = !S.soundOn;
      saveSoundPref();
      updateSoundButton();
      if (S.soundOn) playSound('move');
    });

    $('rematchBtn').addEventListener('click', () => {
      if (isLanMode()) {
        netVoteRematch();
        return;
      }
      hideResult();
      startNewGame(S.settings);
    });
    $('settingsBtn').addEventListener('click', () => {
      if (isLanMode()) {
        hideResult();
        leaveLanRoom(false);
        openNewModal();
        return;
      }
      hideResult();
      openNewModal();
    });
    $('closeResultBtn').addEventListener('click', hideResult);
    resultModal.addEventListener('click', (event) => {
      if (event.target === resultModal) hideResult();
    });

    // ------------------------------ сеть
    if (lanBtn) lanBtn.addEventListener('click', openLanModal);
    if (lanBadge) lanBadge.addEventListener('click', openLanModal);
    if (lanClose) lanClose.addEventListener('click', closeLanModal);
    if (lanModal) {
      lanModal.addEventListener('click', (event) => {
        if (event.target === lanModal) closeLanModal();
      });
    }
    const lanNameInput = $('lanName');
    if (lanNameInput) {
      lanNameInput.addEventListener('input', () => showLanError(''));
      lanNameInput.addEventListener('change', () => {
        const value = lanNameInput.value.trim().slice(0, 24);
        if (value) {
          NET.playerName = value;
          storeSet('local', NET_NAME_KEY, value);
        }
      });
    }
    const lanCodeInput = $('lanCodeInput');
    if (lanCodeInput) {
      lanCodeInput.addEventListener('input', () => {
        lanCodeInput.value = lanCodeInput.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 4);
        showLanError('');
      });
      lanCodeInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          netJoinRoom(lanCodeInput.value);
        }
      });
    }
    const lanRoomNameInput = $('lanRoomName');
    if (lanRoomNameInput) {
      lanRoomNameInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          netCreateRoom();
        }
      });
    }
    $('lanCreateBtn').addEventListener('click', netCreateRoom);
    $('lanJoinBtn').addEventListener('click', () => {
      netJoinRoom(lanCodeInput ? lanCodeInput.value : '');
    });
    $('lanRefreshBtn').addEventListener('click', () => {
      showLanError('');
      if (NET.open) refreshNetRooms();
      else connectNet();
    });
    $('lanCopyBtn').addEventListener('click', copyLanInvite);
    $('lanReadyBtn').addEventListener('click', netToggleReady);
    $('lanStartBtn').addEventListener('click', netStartGame);
    $('lanRematchBtn').addEventListener('click', netVoteRematch);
    $('lanLeaveBtn').addEventListener('click', () => leaveLanRoom(true));

    window.addEventListener('pagehide', () => {
      if (isLanMode()) saveLanGame();
      else saveOfflineGame();
    });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') {
        if (isLanMode()) saveLanGame();
        else saveOfflineGame();
      }
    });

    window.addEventListener('pointerdown', unlockAudio, { once: true });
    window.addEventListener('keydown', unlockAudio, { once: true });

    window.addEventListener('keydown', (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === 'escape') {
        if (lanModal && !lanModal.classList.contains('hidden')) {
          closeLanModal();
        } else if (!newModal.classList.contains('hidden')) {
          closeNewModal();
        } else if (!resultModal.classList.contains('hidden')) {
          hideResult();
        } else if (S.promo) {
          cancelPromotion();
        } else if (S.selected !== null) {
          S.selected = null;
          renderBoard();
          updateStatusUI();
        }
        return;
      }
      if (key === 'u' || key === 'z') {
        if (!canUndo()) return;
        undo();
        return;
      }
      if (key === 'n') {
        if (event.repeat) return;
        openNewModal();
      }
    });

    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(renderBoard, 80);
    });
  }

  function init() {
    if (window.GamesAccount) window.GamesAccount.registerGameSync('chess', [OFFLINE_SAVE_KEY]);
    bindEvents();
    updateSoundButton();
    NET.playerName = accountName() || storeGet('local', NET_NAME_KEY) || '';
    const nameInput = $('lanName');
    if (nameInput) nameInput.value = NET.playerName || 'Игрок';
    const params = new URLSearchParams(location.search);
    const roomParam = ((params.get('room') || params.get('code') || '') + '')
      .trim().toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 4);
    const codeInput = $('lanCodeInput');
    if (codeInput && roomParam) codeInput.value = roomParam;

    const restored = loadOfflineGame();
    if (!restored) startNewGame(S.settings);
    updateLanUI();
    setInterval(updateTimer, 250);

    const session = readLanSession();
    if (session) {
      NET.token = session.token;
      NET.code = session.code;
      connectNet();
    }
    if (roomParam) openLanModal();

    // Небольшой API для проверок в браузере (не влияет на игру).
    window.chessApp = {
      startNewGame,
      undo,
      openLanModal,
      closeLanModal,
      getState: () => (S.state ? E.cloneState(S.state) : null),
      getStatus: () => S.status,
      getSettings: () => Object.assign({}, S.settings),
      isThinking: () => S.thinking,
      getNet: () => ({
        open: NET.open,
        connecting: NET.connecting,
        code: NET.code,
        room: NET.room ? JSON.parse(JSON.stringify(NET.room)) : null,
        playerId: NET.playerId,
        playerName: NET.playerName,
        lanGame: NET.lanGame,
        gameId: NET.gameId,
        rematchPending: NET.rematchPending,
        rooms: NET.rooms.slice(),
      }),
    };
  }

  init();
})();
