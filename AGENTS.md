# AGENTS.md — правила работы над проектом

Единый источник инструкций для всех ИИ-агентов (Claude, Gemini, Qwen, Copilot и других).
Файлы-указатели ссылаются на этот документ. При расхождении правил верен `AGENTS.md`.

## 1. Границы работы

- Работай только в корне репозитория (папка, где лежит этот файл) и его подкаталогах.
- Никогда не поднимайся выше корня: не читай и не меняй файлы родительских директорий.
- Исходные архивы `*.zip` в корне — read-only входные данные. Не изменяй, не удаляй и не коммить их.
- Не переписывай историю git и не делай force-push. Подробности — в разделах 5 и 6.

## 2. Что это за проект

«Игры по локальной сети»: один Python-сервер на порту `27413` раздаёт браузерные игры
соседям по Wi‑Fi. Сторонние библиотеки и интернет не нужны — только Python 3.9+ и браузер.

Все игры и портал обязаны быть адаптивными с гибким интерфейсом: вёрстка подстраивается
под телефон, планшет и десктоп, портретную и альбомную ориентацию, любую ширину окна и
`safe-area`. Не допускаются горизонтальная прокрутка, обрезанные элементы и фиксированные
размеры, ломающие экран. Canvas и игровые поля масштабируются, HUD, меню и модалки
помещаются в видимую область. Сенсорные элементы управления должны быть удобными
(цель не меньше ~44×44 CSS px), управление работает касанием, мышью и клавиатурой.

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
- `Games/hill-climb/` — «Горный заезд» (оригинальная аркадная гонка по холмам).
- `Games/subway-runner/` — Subway Runner; рекорд хранится в `record.json`.
- `Games/tests/test_gateway.py` — тесты общего шлюза.
- `Games/README.md` — пользовательская документация (на русском).
- `Games/games-lan.service` — пример systemd-сервиса (пути через `%h`).
- `Games/android_bridge.py` — Python-бридж для Android-обёртки (запуск/остановка
  `ServerController` через Chaquopy).
- `android/` — отдельный Android-проект (Kotlin + Chaquopy 17.2, minSdk 24):
  WebView-портал, foreground service с WakeLock/WifiLock, встроенный
  QR-генератор на чистом Kotlin (без новых зависимостей), Gradle-задачи
  копируют runtime-файлы из `Games/` без дублирования исходников;
  `android/version.properties` задаёт версию по умолчанию,
  `android/version-from-tag.sh` вычисляет `versionName`/`versionCode` из тега,
  `android/version-from-file.sh` — из файла версии;
  документация — `android/README.md`.
- `.github/workflows/android-ci.yml` — CI-сборка debug APK и upload artifact;
  `.github/workflows/android-release.yml` — CD-конвейер релизов на
  `python-semantic-release/python-semantic-release@v10.7.0` (конфиг в
  `pyproject.toml`, только CI, без runtime-зависимостей): при push в `main`
  PSR определяет версию по Conventional Commits, обновляет
  `android/version.properties` и `CHANGELOG.md`, собирает подписанный release
  APK, проверяет подпись `apksigner verify --print-certs`, ставит тег
  `v<version>` и публикует `games-lan-<version>-release.apk` в GitHub Release
  и artifact; ручной `workflow_dispatch` поддерживает `force`
  (`auto`/`patch`/`minor`/`major`). Для релиза обязательны secrets
  `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`,
  `ANDROID_KEY_PASSWORD`; без secrets авторелиз из `main` пропускается с
  предупреждением, ручной запуск падает с ошибкой.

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

# Android APK (нужны JDK 17, Android SDK 34, Gradle 8.7+, Python для Chaquopy)
cd android && gradle :app:assembleDebug
```

- Android-проект не собирается в Termux-окружении без `java`, `gradle` и
  Android SDK: в этом случае явно фиксируй ограничение и не выдумывай успешную
  сборку. Python-тесты (`Games/tests/test_android_integration.py`) проверяют
  серверную подготовку: `GAMES_STATIC_ROOT`, перенос `record.json`,
  `ServerController` и `android_bridge`; `Games/tests/test_android_ci.py`
  проверяет наличие и ключевые шаги Android CI/CD workflow, signing-конфиг и
  документацию. Реальную сборку APK проверяет GitHub Actions после push.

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
  `gateway`, `portal`, `auth`, `accounts`, `android`, `agents`, `git`.
- Тело коммита — по необходимости: что и зачем. Ломающее изменение: `BREAKING CHANGE: ...`.
- Трейлер `Source-Archive:` встречается только в исторических коммитах импорта; в новых не нужен.
- Отмена опубликованного изменения: `git revert <sha>` — создаётся новый коммит `revert(scope): ...`.
- **Ошибка push:** не делай `git reset --hard`, `git push --force`, `commit --amend` для уже
  отправленных коммитов и не переписывай историю. Исправляй новым коммитом; если нужно отменить
  предыдущее изменение — пиши revert-коммит и отправляй его.
- Перед коммитом проверь `git status` и `git diff --cached --stat`: в индексе не должно быть
  `*.zip`, `__pycache__`, `*.pyc`, `Games/data/`.

## 6. Ветки и GitHub Flow

- `main` — всегда рабочая и готовая к запуску ветка. Прямые коммиты и push в `main` запрещены.
- Для каждой задачи, доработки или исправления создавай короткую ветку от свежего `main`:

```bash
git switch main
git pull --ff-only
git switch -c feat/tanki-mobile-controls
```

- Имя ветки: `<type>/<scope>-<краткое-описание>` латиницей в kebab-case,
  например `feat/accounts-sync`, `fix/snake-zone-timer`.
- Одна ветка — одна задача; коммиты внутри ветки — атомарные, по разделу 5.
- Пуш ветки обычный: `git push -u origin <branch>`. Force-push запрещён.
- После пуша открой Pull Request в `main`: опиши, что и зачем изменено, какие тесты
  запущены; для изменений интерфейса укажи проверку на телефоне и десктопе.
- Если `main` ушёл вперёд, а ветка ещё не опубликована — можно локально обновить её от
  `main`. Если ветка уже отправлена — влей `main` в неё обычным merge-коммитом и не
  переписывай опубликованную историю.
- Вливай PR только после прохождения всех тестов и ревью. Предпочтителен merge-коммит
  или fast-forward, сохраняющий атомарные коммиты; squash — только если в PR один
  логический коммит.
- После merge удали ветку и обнови локальный `main`: `git switch main && git pull --ff-only`.
- Срочные исправления идут тем же путём: `fix/...` → PR → merge. Отмена опубликованного
  изменения — через `git revert`, без переписывания истории.

## 7. Код и совместимость

- Python 3.9+ (в окружении 3.14), только стандартная библиотека. Никаких pip-зависимостей,
  CDN и внешних библиотек.
- Сетевой код — `asyncio`; WebSocket и HTTP реализованы на стандартной библиотеке.
  Не ломай протоколы и API без обновления тестов и клиентов.
- Порт по умолчанию — `27413`. Пути к файлам строй через `Path(__file__).resolve()`.
- Текст интерфейса, README и сообщения пользователю — на русском. Коммиты — на английском.
  Следуй стилю и форматированию окружающего файла.
- Секреты не хардкодить: JWT-секрет создаётся в `Games/data/jwt_secret.key` или берётся из
  `GAMES_JWT_SECRET`; каталог данных можно переопределить через `GAMES_DATA_DIR`
  (тогда `record.json` Subway Runner хранится в `subway-record.json` там же),
  корень статики и папок игр — через `GAMES_STATIC_ROOT`, каталог
  Python-исходников игр — через `GAMES_SOURCE_ROOT`.
- Android-обёртка в `android/` не дублирует исходники игр: Gradle-задачи берут
  runtime-файлы из `Games/` (без `data/`, `tests/`, кэшей, `record.json` и
  tkinter-косынки). Сервер запускается через `ServerController` в фоновом
  asyncio-цикле, CLI `python3 server.py` сохраняет прежнее поведение.
- Не меняй другие игры без необходимости. Исторические файлы
  `Games/sea-battle/<!DOCTYPE html>...` не удаляй без явной задачи.
- Сохраняй обратную совместимость API и протоколов; новые поля добавляй аккуратно.
- Любые изменения интерфейса проверяй на мобильной ширине (например, 390×844 и в
  альбомной ориентации) и на десктопе: без горизонтального скролла, перекрытий и
  недоступных кнопок.

## 8. Быстрая карта API

- HTTP: `/` (портал), `/snake/`, `/tanki/`, `/sea-battle/`, `/chess/`, `/solitaire/`,
  `/hill-climb/`, `/subway-runner/`, `/health`, `/api/status`.
- Аккаунты: `/api/auth/register`, `/api/auth/login`, `/api/auth/me`, `/api/auth/logout`.
- Прогресс: `GET/POST /api/progress/<game>`.
- Рекорд Subway Runner: `GET/POST /subway-runner/api/record`.
- WebSocket: `/snake/ws`, `/tanki/ws`, `/chess/ws`.

## 9. Чек-лист перед завершением задачи

- [ ] Я понял задачу, затронутые модули и прочитал их README/тесты.
- [ ] Для новой функциональности или багфикса есть тест, который сначала падал.
- [ ] Точечные и полные тесты проходят с `PYTHONDONTWRITEBYTECODE=1`.
- [ ] `git status` показывает только намеренные изменения; игнорируемые файлы не в индексе.
- [ ] Коммит(ы) оформлены как Conventional Commits на английском.
- [ ] Интерфейс адаптивный: проверены телефон/планшет/десктоп, портрет/альбом, `safe-area`.
- [ ] Если менялся `android/`, проверена сборка там, где есть JDK/Gradle/Android SDK,
      либо явно указано в отчёте и документации, что она недоступна в окружении.
- [ ] README/AGENTS обновлены, если изменились команды, поведение или структура.
- [ ] Работа велась в отдельной ветке, изменения оформлены через Pull Request в `main`.
- [ ] Работа не выходила за пределы корня репозитория.
