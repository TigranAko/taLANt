/* Шахматы — интерфейс: доска, ходы, настройки партии и компьютер-соперник. */
(function () {
  'use strict';

  const E = window.ChessEngine;
  const $ = (id) => document.getElementById(id);

  const LEVEL_NAMES = { easy: 'Лёгкий', medium: 'Средний', hard: 'Сложный' };
  const MODE_NAMES = { ai: 'С компьютером', local: 'Вдвоём' };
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

  function readSoundPref() {
    try {
      return localStorage.getItem('chess_sound') !== '0';
    } catch (_) {
      return true;
    }
  }

  function saveSoundPref() {
    try {
      localStorage.setItem('chess_sound', S.soundOn ? '1' : '0');
    } catch (_) { /* ignore */ }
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
    const bottomColor = aiMode ? S.playerColor : 'w';
    const topColor = E.opposite(bottomColor);
    const levelName = LEVEL_NAMES[S.settings.level] || '';

    if (aiMode) {
      $('bottomAvatar').textContent = '🧑';
      $('bottomName').textContent = 'Вы';
      $('bottomSub').textContent = COLOR_NAMES[bottomColor] + ' · ' + levelName;
      $('topAvatar').textContent = '🤖';
      $('topName').textContent = 'Компьютер';
      $('topSub').textContent = COLOR_NAMES[topColor] + ' · ' + levelName;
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
    $('levelRow').classList.toggle('hidden', S.settings.mode === 'local');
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
    const levelName = LEVEL_NAMES[S.settings.level] || '';

    statusCard.classList.remove('check', 'over', 'thinking');
    thinkingBar.classList.toggle('show', S.thinking && !S.finished);

    if (status.over) {
      statusCard.classList.add('over');
      if (status.type === 'checkmate') {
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

  function performMove(move, byAI) {
    if (!move) return;
    const mover = S.state.turn;
    const oldRect = pieceRect(move.from);
    const san = E.moveToSan(S.state, move);

    S.snapshots.push({
      state: E.cloneState(S.state),
      sanMoves: S.sanMoves.slice(),
      capturedBy: { w: S.capturedBy.w.slice(), b: S.capturedBy.b.slice() },
      mover,
      lastMove: S.lastMove ? { from: S.lastMove.from, to: S.lastMove.to } : null,
    });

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

    if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
      scheduleAI();
    }
  }

  // ------------------------------------------------------------- новая партия
  function startNewGame(settings) {
    const chosen = Object.assign({ mode: 'ai', side: 'w', level: 'medium' }, settings);
    const resolvedSide = chosen.side === 'random'
      ? (Math.random() < 0.5 ? 'w' : 'b')
      : chosen.side;

    stopAI();
    S.resultToken++;

    S.settings = {
      mode: chosen.mode === 'local' ? 'local' : 'ai',
      side: (chosen.side === 'b' || chosen.side === 'random') ? chosen.side : 'w',
      level: LEVEL_NAMES[chosen.level] ? chosen.level : 'medium',
    };
    S.playerColor = S.settings.mode === 'ai' ? resolvedSide : 'w';
    S.flipped = S.settings.mode === 'ai' && S.playerColor === 'b';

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

    if (S.settings.mode === 'ai' && S.state.turn !== S.playerColor) {
      scheduleAI();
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
      ' · Время: ' + formatTime((S.endedAt || Date.now()) - S.startedAt);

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
      hideResult();
      startNewGame(S.settings);
    });
    $('settingsBtn').addEventListener('click', () => {
      hideResult();
      openNewModal();
    });
    $('closeResultBtn').addEventListener('click', hideResult);
    resultModal.addEventListener('click', (event) => {
      if (event.target === resultModal) hideResult();
    });

    window.addEventListener('pointerdown', unlockAudio, { once: true });
    window.addEventListener('keydown', unlockAudio, { once: true });

    window.addEventListener('keydown', (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === 'escape') {
        if (!newModal.classList.contains('hidden')) {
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
    bindEvents();
    updateSoundButton();
    startNewGame(S.settings);
    setInterval(updateTimer, 250);

    // Небольшой API для проверок в браузере (не влияет на игру).
    window.chessApp = {
      startNewGame,
      undo,
      getState: () => (S.state ? E.cloneState(S.state) : null),
      getStatus: () => S.status,
      getSettings: () => Object.assign({}, S.settings),
      isThinking: () => S.thinking,
    };
  }

  init();
})();
