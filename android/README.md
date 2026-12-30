# Android-обёртка «Игры по локальной сети»

Отдельный Android-проект на Kotlin + [Chaquopy](https://chaquo.com/chaquopy/)
17.2.0 (MIT). Он запускает существующий `Games/server.py` внутри APK через
встроенный Python и открывает портал в WebView по адресу
`http://127.0.0.1:27413/`. Исходники игр не дублируются: Gradle-задача при
сборке забирает нужные runtime-файлы из `Games/`.

## Что умеет приложение

- кнопки «Запустить» и «Остановить» сервер;
- WebView с JavaScript и DOM Storage, загружающий локальный портал;
- показ локального и LAN-адресов (например `http://192.168.1.100:27413/`),
  чтобы другие устройства в той же Wi‑Fi-сети открыли игры в своём браузере;
- кнопка «QR-код»: при запущенном сервере открывает адаптивный диалог с QR-кодом
  на первый LAN-адрес (`ServerStatus.lanUrls.firstOrNull()`) и подписью URL,
  чтобы быстро открыть портал на другом телефоне. QR-генератор написан на чистом
  Kotlin (byte mode, Reed-Solomon ECC уровня M, версии 1–10, выбор маски, quiet
  zone), без сторонних библиотек и новых зависимостей;
- foreground service с постоянным уведомлением, `Partial WakeLock` и
  `WifiLock`; при остановке и уничтожении сервиса ресурсы освобождаются;
- запрос разрешения `POST_NOTIFICATIONS` на Android 13+;
- распаковка статики из `assets/games/` в приватный `filesDir/games` и
  Python-исходников из `assets/games-src/` в `filesDir/games-src` при первом
  запуске (и при смене `versionCode`);
- данные аккаунтов и рекорд Subway Runner хранятся в `filesDir/data`.

## Требования для сборки

На машине сборки нужны:

- JDK 17;
- Android SDK с platform 34 и build-tools;
- Gradle 8.7+ (или Android Studio с совместимым Gradle);
- Python 3.10+ для `buildPython` (Chaquopy вызывает его на этапе сборки);
- доступ в интернет на этапе сборки: Gradle и Chaquopy скачивают зависимости
  и встроенный CPython.

В проекте зафиксированы `minSdk = 24`, `compileSdk = 34`, `targetSdk = 34`,
Chaquopy `17.2.0` и Python runtime `3.10` (Chaquopy 17.2 поддерживает
Python 3.10–3.15).

## Сборка и установка

```bash
cd android
gradle :app:assembleDebug
# APK: app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Если `gradle` не установлен глобально, используйте Android Studio или
сгенерируйте wrapper установленным Gradle (`gradle wrapper`). Файл
`local.properties` с путём к SDK создаётся локально и не коммитится.

Версия по умолчанию берётся из `android/version.properties`
(`versionName=1.0.0`; `versionCode` вычисляется как
`major*10000 + minor*100 + patch` — для `1.0.0` это `10000`). В CI эту версию
обновляет Python Semantic Release; локально её можно проверить через
`android/version-from-file.sh`. Для детерминированной сборки из тега задаются
переменные окружения `ANDROID_VERSION_NAME` и `ANDROID_VERSION_CODE` (их
подставляет release-workflow через `android/version-from-tag.sh`: тег `v1.2.3`
→ `versionName=1.2.3`, `versionCode=10203`). Подписанная release-сборка требует
одновременно `ANDROID_KEYSTORE_PATH`, `ANDROID_KEYSTORE_PASSWORD`,
`ANDROID_KEY_ALIAS` и `ANDROID_KEY_PASSWORD`; при запуске задачи `*Release*` без
них Gradle падает с понятной ошибкой.

> **Статус проверки:** в текущем Termux-окружении установлен JDK 17
> (`java`, `keytool`), но нет `gradle` и Android SDK (доступен только `adb`),
> поэтому локальная Gradle-сборка здесь не запускается. APK собирается в
> GitHub Actions (`Android CI`), а готовый APK и QR-диалог проверяются на
> реальном устройстве TECNO KG5m (Android 11) через ADB.

## CI/CD (GitHub Actions)

В репозитории два workflow:

- `.github/workflows/android-ci.yml` — запускается на `pull_request` и `push` в
  `main` при изменениях в `android/**`, `Games/**` или самом workflow, а также
  вручную (`workflow_dispatch`). Ставит JDK 17, Python 3.10, Android SDK 34,
  Gradle 8.7, собирает `gradle :app:assembleDebug` и публикует artifact
  `games-lan-debug-apk` с файлом `app-debug.apk`.
- `.github/workflows/android-release.yml` — CD-конвейер релизов на основе
  `python-semantic-release/python-semantic-release@v10.7.0` (конфигурация в
  `pyproject.toml`, runtime-зависимостей проект не получает):
  - запускается на push в `main`, поэтому версия определяется по
    **Conventional Commits** с момента последнего тега (`fix` → patch,
    `feat` → minor, `BREAKING CHANGE` → major); первый релиз без тегов —
    `v1.0.0`;
  - PSR в режиме `no_operation_mode` вычисляет план (`released`, `version`,
    `tag`); если релиз не нужен, workflow завершается без сборки;
  - если релиз нужен, из тега через `android/version-from-tag.sh` считаются
    `versionName`/`versionCode`, собирается подписанный
    `gradle :app:assembleRelease`, подпись проверяется через
    `apksigner verify --verbose --print-certs`, APK копируется как
    `games-lan-<version>-release.apk` и загружается artifact
    `games-lan-<version>-apk`;
  - только после успешной сборки PSR обновляет `android/version.properties` и
    `CHANGELOG.md`, делает релизный commit (`chore(release): <version> [skip ci]`),
    ставит тег `v<version>`, пушит его и создаёт GitHub Release с release
    notes; затем APK прикрепляется к Release через `gh release upload`;
  - ручной запуск: `workflow_dispatch` из `main` с полем `force`
    (`auto`, `patch`, `minor` или `major`);
  - без secrets подписи обычный `push` в `main` пропускает релиз с
    предупреждением (`::warning::`), чтобы merge не ломал CI; ручной
    `workflow_dispatch` без secrets падает с понятной ошибкой. При защите
    ветки `main`, запрещающей push от `GITHUB_TOKEN`, понадобится отдельный
    PAT (например `RELEASE_TOKEN`) для PSR и checkout.

Secrets для подписанного release APK (Settings → Secrets and variables →
Actions):

| Secret | Назначение |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | release-keystore в base64 (`base64 -w0 ~/release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | пароль keystore |
| `ANDROID_KEY_ALIAS` | имя ключа (например `gameslan`) |
| `ANDROID_KEY_PASSWORD` | пароль ключа |

### Создание keystore и настройка signing secrets

Нужен JDK 17: `keytool -help` должен работать (в Termux:
`pkg install -y openjdk-17`). Keystore и пароли создаются **вне репозитория**;
никогда не коммитьте `release.jks`, пароли или их base64 в git.

```bash
keytool -genkeypair -v -keystore ~/release.jks -alias gameslan \
  -keyalg RSA -keysize 2048 -validity 10000
```

`keytool` запросит пароль keystore и ключа. В JDK 17 используется формат
PKCS12, поэтому пароль ключа должен совпадать с паролем keystore. Затем
установите четыре secrets и проверьте список:

```bash
base64 -w 0 ~/release.jks | gh secret set ANDROID_KEYSTORE_BASE64
gh secret set ANDROID_KEYSTORE_PASSWORD   # вставить пароль keystore
printf '%s' 'gameslan' | gh secret set ANDROID_KEY_ALIAS
gh secret set ANDROID_KEY_PASSWORD        # вставить пароль ключа
gh secret list                            # должно быть 4 записи
```

> **Важно:** `release.jks` и пароли нужно сразу сохранить в надёжном месте
> (менеджер паролей и зашифрованный бэкап). Потеря keystore или паролей делает
> невозможным выпуск обновлений приложения с той же подписью. Пример
> копирования в безопасное место (не в git):
> `cp ~/release.jks /path/to/secure-backup/release.jks`.

Для автоматического выпуска версии (CD):

1. Влить PR в `main` с обычным Conventional Commit, например
   `feat(android): ...` или `fix(games): ...`.
2. Workflow `Android Release` сам определит следующую версию по истории
   коммитов, обновит `android/version.properties` и `CHANGELOG.md` (включая
   `versionName`; вручную его менять не нужно), создаст тег `v<version>`,
   соберёт подписанный `games-lan-<version>-release.apk` и опубликует GitHub
   Release.

Первый релиз или ручной выпуск (например, patch без новых коммитов):

```bash
gh workflow run android-release.yml -f force=auto
# или принудительно:
gh workflow run android-release.yml -f force=patch
# дождаться завершения:
gh run list --workflow="Android Release" --limit 5
gh run watch <run-id>
```

Сборка выполняется на GitHub-hosted раннере с интернетом (Chaquopy скачивает
встроенный CPython). Локально в Termux workflow не запускается; результат
нужно смотреть во вкладке Actions после push.

## Как устроена сборка

Задачи в `app/build.gradle.kts`:

- `preparePythonSources` копирует в `build/generated/chaquopy/python` только
  Python-файлы, нужные серверу: `Games/server.py`, `Games/auth.py`,
  `Games/android_bridge.py`, серверы/модули `snake-survival`, `tanki`,
  `sea-battle`, `chess`. Без `tests/`, `data/`, `record.json`, настольной
  tkinter-косынки и кэшей.
- `prepareGameAssets` копирует в `assets/games/` статику портала и игр
  (`static/`, `snake-survival/static/`, `tanki/static/`, файлы
  `sea-battle`, `chess`, `solitaire-web`, `hill-climb`, `subway-runner`).
  `tests/`, `data/`, `__pycache__`, `*.pyc`, `record.json` и папка
  `solitaire/` исключены.
- `preparePythonAssets` копирует те же Python-файлы в `assets/games-src/`,
  чтобы на устройстве `Games/server.py` мог загружать модули игр по
  файловым путям из распакованного `filesDir/games-src` (а не из виртуального
  пути внутри APK).
- `preBuild` зависит от всех трёх задач.

`ServerBridge.localLanUrls()` определяет LAN-адреса через
`java.net.NetworkInterface` (активные не-loopback IPv4-интерфейсы, без
link-local) и объединяет их с `lan_urls` от Python: в Chaquopy на Android
`socket.gethostname()` не даёт LAN-адрес. Поэтому в интерфейсе отображается
рабочий адрес вида `http://192.168.0.105:27413/`.

При первом запуске `ServerBridge.extractStaticAssets()` распаковывает
`assets/games/` в `filesDir/games`, `assets/games-src/` в
`filesDir/games-src` и ставит маркер версии в `filesDir`. Kotlin вызывает
Python-бридж `Games/android_bridge.py`:

```kotlin
ServerBridge.start(context)
// Python: android_bridge.start_json(
//   host="0.0.0.0", port=27413,
//   data_dir=filesDir/data,
//   static_root=filesDir/games,
//   source_root=filesDir/games-src,
// )
```

`android_bridge` выставляет `GAMES_DATA_DIR`, `GAMES_STATIC_ROOT` и
`GAMES_SOURCE_ROOT` и запускает `Games/server.py` через `ServerController` в
фоновом потоке с собственным asyncio event loop. `stop()` + `status_json()`
корректно закрывают сокет, игровые хабы и цикл событий. CLI
`python3 Games/server.py` при этом не меняется.

## Разрешения и сеть

Манифест запрашивает:

- `INTERNET`, `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE`;
- `WAKE_LOCK`;
- `FOREGROUND_SERVICE` и `FOREGROUND_SERVICE_SPECIAL_USE` (сервис объявлен с
  `foregroundServiceType="specialUse"` и property
  `android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE`);
- `POST_NOTIFICATIONS` для Android 13+ (запрашивается в рантайме).

`usesCleartextTraffic="false"`, а `network_security_config.xml` разрешает
cleartext только для `localhost` и `127.0.0.1` — WebView открывает локальный
сервер. Другие устройства подключаются к LAN-адресу из своего браузера.

## Структура

```text
android/
├── .gitignore
├── settings.gradle.kts
├── build.gradle.kts
├── gradle.properties
├── (корень репозитория: pyproject.toml — конфиг Python Semantic Release)
├── version.properties
├── version-from-tag.sh
├── version-from-file.sh
└── app/
    ├── build.gradle.kts
    ├── proguard-rules.pro
    └── src/main/
        ├── AndroidManifest.xml
        ├── java/ru/talant/gameslan/
        │   ├── MainActivity.kt
        │   ├── GameServerService.kt
        │   ├── QrCodeGenerator.kt
        │   └── ServerBridge.kt
        └── res/
            ├── layout/activity_main.xml
            ├── layout/dialog_qr.xml
            ├── values/{strings,colors,themes}.xml
            ├── xml/network_security_config.xml
            └── drawable/{ic_launcher,ic_notification,bg_dialog}.xml
```

## Ограничения MVP

- QR-код поддерживает только byte mode, ECC уровня M и версии 1–10 (до 213
  байт UTF-8 — с запасом для LAN-URL вида `http://192.168.0.105:27413/`).
- На устройстве проверено только на TECNO KG5m (Android 11); другие версии
  Android и прошивки не проверялись.
- В сборку попадает Python runtime Chaquopy, поэтому APK будет заметно
  больше обычного; сторонние Python-пакеты не добавлялись.
- WebView открывает только `localhost`/`127.0.0.1`; для других устройств
  используется их собственный браузер по LAN-адресу.
- Для фоновой работы на некоторых прошивках может потребоваться отключить
  оптимизацию батареи для приложения.
