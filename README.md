# yamusic-download

CLI-приложение для скачивания треков, альбомов и плейлистов Яндекс Музыки.

Использует `yandex-music==3.0.0` для авторизации, чтения плейлистов, выбора доступных вариантов скачивания и скачивания аудио. Метаданные и обложка записываются через `mutagen` на основе данных, полученных из `yandex-music`: ID3 для mp3 и Vorbis/Picture для flac.

## Установка зависимостей

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync
```

## Установка команды для текущего пользователя

Чтобы запускать `yamusic-download` из любой директории без перехода в каталог проекта:

```bash
./scripts/install-user-command.sh
```

Скрипт создает `~/.local/bin/yamusic-download`, который запускает `uv run yamusic-download` из текущего checkout проекта.

## Аутентификация

Без авторизации библиотека может отдавать только 30-секундные превью. Рекомендуемый вариант:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download login
```

Команда откроет OAuth Device Flow: перейдите по показанной ссылке, введите код, после чего access token будет сохранен в `~/.config/yamusic-download/token.json`.

Также можно передать токен явно:

```bash
YANDEX_MUSIC_TOKEN=... UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "https://music.yandex.ru/users/<owner>/playlists/<kind>" ./music
```

или:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download --token ... "https://music.yandex.ru/users/<owner>/playlists/<kind>" ./music
```

## Скачивание

Плейлист целиком:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "https://music.yandex.ru/users/<owner>/playlists/<kind>" ./downloads
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "https://music.yandex.ru/playlists/<uuid>" ./downloads
```

Плейлист в коротком формате:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "<owner>:<kind>" ./downloads
```

Ограничение диапазона треков в плейлисте:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download --range 1:50 "<playlist>" ./downloads
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download --range -50: "<playlist>" ./downloads
```

Диапазон 1-based, правая граница включительно: `1:50` скачивает с 1 по 50 трек, `-50:` скачивает последние 50 треков.

Альбом целиком:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "https://music.yandex.ru/album/<album_id>" ./downloads
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "album:<album_id>" ./downloads
```

По умолчанию треки альбома сохраняются в формате `Исполнитель - Название.ext`. Чтобы для альбомов использовать формат `01 - Название.ext`, передайте `--album-track-filenames`:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download --album-track-filenames "https://music.yandex.ru/album/<album_id>" ./downloads
```

Одиночный трек:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "https://music.yandex.ru/album/<album_id>/track/<track_id>" ./downloads
UV_CACHE_DIR=/tmp/uv-cache uv run yamusic-download "track:<track_id>:<album_id>" ./downloads
```

По умолчанию приложение выбирает `--codec best`: flac, если API библиотеки его вернул, иначе лучший mp3. В установленной версии `yandex-music==3.0.0` метод `Track.download` документирует `mp3` и `aac`, поэтому flac зависит от того, вернет ли сервис такой `DownloadInfo` для конкретного трека/аккаунта.

`--codec flac` работает как предпочтение: если flac недоступен, приложение скачает лучший доступный вариант и напечатает предупреждение. Для строгого режима используйте `--strict-codec`.

Имена файлов имеют формат `Исполнитель - Название.ext`, без добавленного номера трека. Исключение включается только для альбомов через `--album-track-filenames`. Если такой файл уже есть, он пропускается; используйте `--overwrite`, чтобы перезаписать его.

Полезные опции:

```bash
uv run yamusic-download --no-tags "<playlist>" ./downloads
uv run yamusic-download --overwrite "<playlist>" ./downloads
uv run yamusic-download --cover-size 600x600 "<playlist>" ./downloads
uv run yamusic-download --range 10:20 "<playlist>" ./downloads
uv run yamusic-download --album-track-filenames "<album>" ./downloads
uv run yamusic-download --codec mp3 "<playlist>" ./downloads
uv run yamusic-download --codec flac "<playlist>" ./downloads
uv run yamusic-download --codec flac --strict-codec "<playlist>" ./downloads
uv run yamusic-download --codec best "<playlist>" ./downloads
```
