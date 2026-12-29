# AGENTS.md — правила работы над проектом

Единый источник инструкций для всех ИИ-агентов (Claude, Gemini, Qwen, Copilot и других).
Файлы-указатели ссылаются на этот документ. При расхождении правил верен `AGENTS.md`.

## 1. Границы работы

- Работай только в корне репозитория (папка, где лежит этот файл) и его подкаталогах.
- Никогда не поднимайся выше корня: не читай и не меняй файлы родительских директорий.
- Исходные архивы `*.zip` в корне — read-only входные данные. Не изменяй, не удаляй и не коммить их.
- Не переписывай историю git и не делай force-push. Подробности — в разделе 5.

## 2. Что это за проект

«Игры по локальной сети»: один Python-сервер на порту `27413` раздаёт браузерные игры
соседям по Wi‑Fi. Сторонние библиотеки и интернет не нужны — только Python 3.9+ и браузер.

- `Games/server.py` — общий шлюз: портал, статика, WebSocket-игры, `/api/status`, `/health`,
  `/api/auth/*`, `/api/progress/*`, `/subway-runner/api/record`.
- `Games/auth.py` — аккаунты, JWT, прогресс; данные лежат в `Games/data/` (SQLite + ключ).
- `Games/static/` — главная страница (`index.html`), общий UI аккаунта (`account.js`), favicon.
- `Games/snake-survival/` — «Змейка: выживание»: `simulation.py`, `bots.py`, `server.py`, `static/`, `tests/`.
- `Games/tanki/` — «Танчики»: `sim.py`, `bots.py`, `server.py`, `static/`, `tests/`.
- `Games/sea-battle/` — «Морской бой»: `server.py`, `tests/`, статические файлы клиента.
- `Games/chess/` — шахматы: `engine.js`, `app.js`, `server.py`, `tests/perft.html`.
- `Games/solitaire-web/` — веб-косынка (раздаётся как `/solitaire/`).
- `Games/solitaire/` — настольная tkinter-косынка.
- `Games/hill-climb/` — Hill Climb Racing.
- `Games/subway-runner/` — Subway Runner; рекорд хранится в `record.json`.
- `Games/tests/test_gateway.py` — тесты общего шлюза.
- `Games/README.md` — пользовательская документация (на русском).
- `Games/games-lan.service` — пример systemd-сервиса (пути через `%h`).

## 3. Запуск и тесты

```bash
# Общий сервер: http://localhost:27413/
cd Games && python3 server.py

# Другой порт/адрес
cd Games && python3 server.py --port 8080 --host 127.0.0.1

# Тесты (всегда с PYTHONDONTWRITEBYTECODE=1, чтобы не создавать __pycache__)
cd Games && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
cd Games/snake-survival && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
cd Games/tanki && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
cd Games/sea-battle && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```

- Точечный тест: добавь `-p 'test_simulation.py' -v` и запускай из папки нужной игры.
- Шахматный движок проверяется в браузере на `/chess/tests/perft.html` (или локально из `Games/chess/`).
- `Games/auth.py` покрыт `Games/tests/test_auth.py`; интеграция шлюза, аккаунтов,
  клиентов и WebSocket-токенов — в `Games/tests/test_gateway.py`. Для `Games/chess/server.py`
  и логики `Games/static/account.js` отдельных юнит-тестов пока нет — при изменении
  сначала добавь тесты.
- Тесты могут создавать `Games/data/` (SQLite и `jwt_secret.key`). Это runtime-данные:
  они в `.gitignore`, их нельзя коммитить и нельзя удалять без явной просьбы.

## 4. TDD — обязательный порядок изменений

1. Прочитай задачу, нужный модуль, его README и существующие тесты.
2. Сначала напиши или измени тест, выражающий требование. Запусти точечный тест и убедись,
   что он падает по нужной причине.
3. Напиши минимальный код, чтобы тест стал зелёным.
4. Запусти точечный тест, затем все наборы из раздела 3. Все тесты должны проходить.
5. Рефактори только при зелёных тестах.
6. Обнови README/AGENTS, если изменились поведение, команды или структура.

- Новую функциональность и багфиксы нельзя делать без теста. Для багфикса сначала воспроизведи баг тестом.
- Нельзя ослаблять, пропускать или удалять тесты, чтобы «подогнать» их под код.
- Если тесты не проходят — не коммить изменения (кроме случая, когда пользователь явно просит иначе).

## 5. Коммиты и git

- Формат: Conventional Commits на английском — `type(scope): summary`.
  Summary в повелительном наклонении, с маленькой буквы, без точки в конце.
- Типы: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `revert`.
- Примеры:
  - `feat(snake): add blitz mode`
  - `fix(sea-battle): reject occupied cell`
  - `test(auth): cover token expiry`
- Scope: `snake`, `tanki`, `sea-battle`, `chess`, `solitaire`, `subway`, `hill-climb`,
  `gateway`, `portal`, `auth`, `accounts`, `agents`, `git`.
- Тело коммита — по необходимости: что и зачем. Ломающее изменение: `BREAKING CHANGE: ...`.
- Трейлер `Source-Archive:` встречается только в исторических коммитах импорта; в новых не нужен.
- Отмена опубликованного изменения: `git revert <sha>` — создаётся новый коммит `revert(scope): ...`.
- **Ошибка push:** не делай `git reset --hard`, `git push --force`, `commit --amend` для уже
  отправленных коммитов и не переписывай историю. Исправляй новым коммитом; если нужно отменить
  предыдущее изменение — пиши revert-коммит и отправляй его.
- Перед коммитом проверь `git status` и `git diff --cached --stat`: в индексе не должно быть
  `*.zip`, `__pycache__`, `*.pyc`, `Games/data/`.

## 6. Код и совместимость

- Python 3.9+ (в окружении 3.14), только стандартная библиотека. Никаких pip-зависимостей,
  CDN и внешних библиотек.
- Сетевой код — `asyncio`; WebSocket и HTTP реализованы на стандартной библиотеке.
  Не ломай протоколы и API без обновления тестов и клиентов.
- Порт по умолчанию — `27413`. Пути к файлам строй через `Path(__file__).resolve()`.
- Текст интерфейса, README и сообщения пользователю — на русском. Коммиты — на английском.
  Следуй стилю и форматированию окружающего файла.
- Секреты не хардкодить: JWT-секрет создаётся в `Games/data/jwt_secret.key` или берётся из
  `GAMES_JWT_SECRET`; каталог данных можно переопределить через `GAMES_DATA_DIR`.
- Не меняй другие игры без необходимости. Исторические файлы
  `Games/sea-battle/<!DOCTYPE html>...` не удаляй без явной задачи.
- Сохраняй обратную совместимость API и протоколов; новые поля добавляй аккуратно.

## 7. Быстрая карта API

- HTTP: `/` (портал), `/snake/`, `/tanki/`, `/sea-battle/`, `/chess/`, `/solitaire/`,
  `/hill-climb/`, `/subway-runner/`, `/health`, `/api/status`.
- Аккаунты: `/api/auth/register`, `/api/auth/login`, `/api/auth/me`, `/api/auth/logout`.
- Прогресс: `GET/POST /api/progress/<game>`.
- Рекорд Subway Runner: `GET/POST /subway-runner/api/record`.
- WebSocket: `/snake/ws`, `/tanki/ws`, `/chess/ws`.

## 8. Чек-лист перед завершением задачи

- [ ] Я понял задачу, затронутые модули и прочитал их README/тесты.
- [ ] Для новой функциональности или багфикса есть тест, который сначала падал.
- [ ] Точечные и полные тесты проходят с `PYTHONDONTWRITEBYTECODE=1`.
- [ ] `git status` показывает только намеренные изменения; игнорируемые файлы не в индексе.
- [ ] Коммит(ы) оформлены как Conventional Commits на английском.
- [ ] README/AGENTS обновлены, если изменились команды, поведение или структура.
- [ ] Работа не выходила за пределы корня репозитория.
