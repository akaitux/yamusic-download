from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TCON, TDRC, TIT2, TPE1, TPOS, TRCK
from yandex_music import Client

TOKEN_ENV = "YANDEX_MUSIC_TOKEN"
DEFAULT_TOKEN_FILE = Path.home() / ".config" / "yamusic-download" / "token.json"
FILENAME_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
CODEC_EXTENSIONS = {
    "flac": ".flac",
    "mp3": ".mp3",
    "aac": ".aac",
}


@dataclass(frozen=True)
class PlaylistRef:
    owner: str | int | None
    kind: str | int


@dataclass(frozen=True)
class UuidPlaylistRef:
    uuid: str


@dataclass(frozen=True)
class AlbumRef:
    album_id: str


@dataclass(frozen=True)
class TrackSelection:
    playlist_index: int
    track: Any


def main() -> None:
    args = parse_args()

    try:
        if args.command == "login":
            login(args)
        else:
            download(args)
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        raise SystemExit(130) from None
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help"}:
        parser = build_parser()
        parser.print_help()
        raise SystemExit(0)

    if argv[0] == "login":
        parser = build_login_parser()
        args = parser.parse_args(argv[1:])
        args.command = "login"
        return args

    if argv[0] == "download":
        argv.pop(0)

    parser = build_download_parser()
    args = parser.parse_args(argv)
    args.command = "download"
    return args


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yamusic-download",
        description="Download Yandex Music tracks, albums, or playlists.",
        epilog="Commands: login, download. The download command is optional: yamusic-download URL DIR.",
    )
    parser.add_argument("source_url", nargs="?", help="track/album/playlist URL, owner:kind, or track:<id>")
    parser.add_argument("output_dir", nargs="?", type=Path, help="directory for downloaded audio files")
    add_common_args(parser)
    add_download_options(parser)
    return parser


def build_login_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yamusic-download login")
    add_common_args(parser)
    parser.add_argument("--timeout", type=float, default=None, help="login wait timeout in seconds")
    return parser


def build_download_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yamusic-download download")
    add_common_args(parser)
    parser.add_argument("source_url", nargs="?", help="track/album/playlist URL, owner:kind, or track:<id>")
    parser.add_argument("output_dir", nargs="?", type=Path, help="directory for downloaded audio files")
    add_download_options(parser)
    return parser


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--token-file",
        type=Path,
        default=DEFAULT_TOKEN_FILE,
        help=f"token JSON path, default: {DEFAULT_TOKEN_FILE}",
    )


def add_download_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--token", help=f"Yandex Music OAuth token; overrides {TOKEN_ENV} and token file")
    parser.add_argument(
        "--no-tags",
        action="store_true",
        help="do not write ID3 metadata and embedded cover art",
    )
    parser.add_argument(
        "--cover-size",
        default="1000x1000",
        help="cover size requested from Yandex Music, default: 1000x1000",
    )
    parser.add_argument(
        "--range",
        dest="track_range",
        help="playlist item range, 1-based and inclusive, for example 1:50 or -50:",
    )
    parser.add_argument(
        "--codec",
        choices=["best", "mp3", "flac", "aac"],
        default="best",
        help="preferred audio codec, default: best (flac if available, otherwise best mp3)",
    )
    parser.add_argument(
        "--strict-codec",
        action="store_true",
        help="fail instead of falling back when the requested codec is unavailable",
    )
    parser.add_argument(
        "--album-track-filenames",
        action="store_true",
        help="for album downloads, name files as 01 - Title.ext instead of Artist - Title.ext",
    )
    parser.add_argument("--overwrite", action="store_true", help="overwrite existing audio files")


def login(args: argparse.Namespace) -> None:
    client = Client()

    def on_code(code: Any) -> None:
        print(f"Open {code.verification_url} and enter code: {code.user_code}")

    token = client.device_auth(on_code=on_code, timeout=args.timeout)
    token_data = {
        "access_token": token.access_token,
        "refresh_token": token.refresh_token,
        "expires_in": token.expires_in,
        "token_type": token.token_type,
    }
    args.token_file.parent.mkdir(parents=True, exist_ok=True)
    args.token_file.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    print(f"Token saved to {args.token_file}")


def download(args: argparse.Namespace) -> None:
    if not args.source_url or not args.output_dir:
        raise ValueError("source_url and output_dir are required")

    token = resolve_token(args)
    client = Client(token).init()

    track_id = parse_track_id(args.source_url)
    if track_id is not None:
        if args.track_range:
            raise ValueError("--range can be used only with playlists")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        tracks = client.tracks([track_id])
        if not tracks:
            raise ValueError("track was not found or is not accessible")
        download_track(args, TrackSelection(playlist_index=1, track=tracks[0]), include_index=False)
        return

    album_ref = parse_album_ref(args.source_url)
    if album_ref is not None:
        if args.track_range:
            raise ValueError("--range can be used only with playlists")
        album = client.albums_with_tracks(album_ref.album_id)
        if album is None:
            raise ValueError("album was not found or is not accessible")

        album_tracks = select_album_tracks(album)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        print(f"Album: {album.title or album.id} ({len(album_tracks)} tracks)")

        for selection in album_tracks:
            download_track(
                args,
                selection,
                include_index=True,
                numbered_filename=args.album_track_filenames,
            )
        return

    playlist_ref = parse_playlist_ref(args.source_url)
    if isinstance(playlist_ref, UuidPlaylistRef):
        playlist = client.playlist(playlist_ref.uuid)
    else:
        playlist = client.users_playlists(playlist_ref.kind, user_id=playlist_ref.owner)
    if playlist is None:
        raise ValueError("playlist was not found or is not accessible")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    selected_tracks = select_playlist_tracks(playlist.tracks, args.track_range)
    print(
        f"Playlist: {playlist.title or playlist.playlist_id} "
        f"({len(selected_tracks)} of {len(playlist.tracks)} tracks)"
    )

    for selection in selected_tracks:
        selection = TrackSelection(
            playlist_index=selection.playlist_index,
            track=selection.track.track or selection.track.fetch_track(),
        )
        download_track(args, selection, include_index=True)


def download_track(
    args: argparse.Namespace,
    selection: TrackSelection,
    include_index: bool,
    numbered_filename: bool = False,
) -> None:
    info = best_download_info(selection.track, args.codec, args.strict_codec)
    filename = build_filename(
        selection.track,
        info.codec,
        track_number=selection.playlist_index if numbered_filename else None,
    )
    target = unique_target(args.output_dir, filename, args.overwrite)
    if target.exists() and not args.overwrite:
        print(f"Skip existing: {target.name}")
        return

    prefix = f"{selection.playlist_index:03d}: " if include_index else ""
    print(f"Download {prefix}{display_track(selection.track)} [{info.codec} {info.bitrate_in_kbps} kbps]")
    info.download(str(target))

    if not args.no_tags:
        write_tags(target, selection.track, selection.playlist_index, args.cover_size, info.codec)


def resolve_token(args: argparse.Namespace) -> str:
    if args.token:
        return args.token
    if env_token := os.environ.get(TOKEN_ENV):
        return env_token
    if args.token_file.exists():
        data = json.loads(args.token_file.read_text(encoding="utf-8"))
        token = data.get("access_token") or data.get("token")
        if token:
            return token
    raise ValueError(
        f"authentication token is required; run `yamusic-download login`, set {TOKEN_ENV}, or pass --token"
    )


def parse_playlist_ref(value: str) -> PlaylistRef | UuidPlaylistRef:
    if re.fullmatch(r"[^:/?#]+:\d+", value) and not value.startswith(("track:", "album:")):
        owner, kind = value.split(":", 1)
        return PlaylistRef(owner=owner, kind=int(kind))

    parsed = urlparse(value)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 4 and parts[0] == "users" and parts[2] == "playlists":
        return PlaylistRef(owner=parts[1], kind=parse_kind(parts[3]))
    if len(parts) >= 2 and parts[0] == "playlists":
        return UuidPlaylistRef(uuid=parts[1])

    raise ValueError(
        "expected URL like https://music.yandex.ru/users/<owner>/playlists/<kind>, "
        "https://music.yandex.ru/playlists/<uuid>, https://music.yandex.ru/album/<album_id>, "
        "or owner:kind"
    )


def parse_album_ref(value: str) -> AlbumRef | None:
    if value.startswith("album:"):
        album_id = value.removeprefix("album:")
        if album_id:
            return AlbumRef(album_id=album_id)

    parsed = urlparse(value)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0] == "album" and (len(parts) == 2 or parts[2] != "track"):
        return AlbumRef(album_id=parts[1])

    return None


def parse_track_id(value: str) -> str | None:
    if value.startswith("track:"):
        return value.removeprefix("track:")

    if re.fullmatch(r"\d+", value) or re.fullmatch(r"\d+:\d+", value):
        return value

    parsed = urlparse(value)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 4 and parts[0] == "album" and parts[2] == "track":
        album_id = parts[1]
        track_id = parts[3]
        return f"{track_id}:{album_id}"
    if len(parts) >= 2 and parts[0] == "track":
        return parts[1]

    return None


def parse_kind(value: str) -> str | int:
    return int(value) if value.isdigit() else value


def select_playlist_tracks(tracks: list[Any], track_range: str | None) -> list[TrackSelection]:
    if not track_range:
        return [TrackSelection(playlist_index=index, track=track) for index, track in enumerate(tracks, start=1)]

    start, stop = parse_track_range(track_range, len(tracks))
    return [
        TrackSelection(playlist_index=index, track=track)
        for index, track in enumerate(tracks[start:stop], start=start + 1)
    ]


def select_album_tracks(album: Any) -> list[TrackSelection]:
    tracks = [
        track
        for volume in album.volumes or []
        for track in volume
    ]
    return [TrackSelection(playlist_index=index, track=track) for index, track in enumerate(tracks, start=1)]


def parse_track_range(value: str, total: int) -> tuple[int, int]:
    if ":" not in value:
        position = parse_positive_index(value, total)
        return position, position + 1

    start_text, stop_text = value.split(":", 1)
    if ":" in stop_text:
        raise ValueError("--range must contain at most one ':'")

    if start_text.startswith("-"):
        count = parse_positive_int(start_text[1:], "--range tail count")
        if stop_text:
            raise ValueError("--range tail form must look like -50:")
        return max(total - count, 0), total

    start = parse_positive_index(start_text, total) if start_text else 0
    stop = parse_positive_int(stop_text, "--range end") if stop_text else total
    stop = min(stop, total)
    if start > stop:
        raise ValueError("--range start must not be greater than end")
    return start, stop


def parse_positive_index(value: str, total: int) -> int:
    index = parse_positive_int(value, "--range start")
    if index > total:
        return total
    return index - 1


def parse_positive_int(value: str, name: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"{name} must be a positive integer")
    return int(value)


def best_download_info(track: Any, codec: str, strict_codec: bool) -> Any:
    infos = [info for info in track.get_download_info() if not info.preview]
    if codec == "best":
        return best_available_download_info(track, infos)

    codec_infos = [info for info in infos if info.codec == codec]
    if codec_infos:
        return max(codec_infos, key=lambda info: info.bitrate_in_kbps)

    if strict_codec:
        available = ", ".join(sorted({info.codec for info in infos})) or "none"
        raise ValueError(f"{codec} download is unavailable for {display_track(track)}; available: {available}")

    fallback = best_available_download_info(track, infos)
    print(
        f"Warning: {codec} is unavailable for {display_track(track)}; "
        f"using {fallback.codec} {fallback.bitrate_in_kbps} kbps",
        file=sys.stderr,
    )
    return fallback


def best_available_download_info(track: Any, infos: list[Any]) -> Any:
    flac_infos = [info for info in infos if info.codec == "flac"]
    if flac_infos:
        return max(flac_infos, key=lambda info: info.bitrate_in_kbps)

    mp3_infos = [info for info in infos if info.codec == "mp3"]
    if mp3_infos:
        return max(mp3_infos, key=lambda info: info.bitrate_in_kbps)

    if infos:
        return max(infos, key=lambda info: info.bitrate_in_kbps)
    raise ValueError(f"download is unavailable for {display_track(track)}")


def build_filename(track: Any, codec: str, track_number: int | None = None) -> str:
    extension = CODEC_EXTENSIONS.get(codec, f".{sanitize_filename(codec).lower()}")
    if track_number is not None:
        title = track.title or str(track.id)
        return f"{track_number:02d} - {sanitize_filename(title)}{extension}"
    return f"{sanitize_filename(display_track(track))}{extension}"


def display_track(track: Any) -> str:
    artists = ", ".join(artist.name for artist in track.artists if getattr(artist, "name", None))
    title = track.title or str(track.id)
    return f"{artists} - {title}" if artists else title


def sanitize_filename(value: str) -> str:
    value = FILENAME_FORBIDDEN.sub("_", value).strip(" .")
    return re.sub(r"\s+", " ", value)[:180] or "track"


def unique_target(output_dir: Path, filename: str, overwrite: bool) -> Path:
    target = output_dir / filename
    return target


def write_tags(path: Path, track: Any, playlist_index: int, cover_size: str, codec: str) -> None:
    if codec == "flac":
        write_flac_tags(path, track, playlist_index, cover_size)
        return
    if codec != "mp3":
        print(f"Warning: tags are not implemented for codec {codec}", file=sys.stderr)
        return

    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.delall("TIT2")
    tags.add(TIT2(encoding=3, text=track.title or str(track.id)))

    artists = [artist.name for artist in track.artists if getattr(artist, "name", None)]
    if artists:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=3, text=artists))

    album = track.albums[0] if track.albums else None
    if album and album.title:
        tags.delall("TALB")
        tags.add(TALB(encoding=3, text=album.title))
    if album and album.genre:
        tags.delall("TCON")
        tags.add(TCON(encoding=3, text=album.genre))
    if album and (album.year or album.release_date):
        tags.delall("TDRC")
        tags.add(TDRC(encoding=3, text=str(album.release_date or album.year)))

    track_position = getattr(album, "track_position", None) if album else None
    if track_position and getattr(track_position, "index", None):
        tags.delall("TRCK")
        tags.add(TRCK(encoding=3, text=str(track_position.index)))
    else:
        tags.delall("TRCK")
        tags.add(TRCK(encoding=3, text=str(playlist_index)))
    if track_position and getattr(track_position, "volume", None):
        tags.delall("TPOS")
        tags.add(TPOS(encoding=3, text=str(track_position.volume)))

    cover = download_cover_bytes(track, cover_size)
    if cover:
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover))

    tags.save(path)


def write_flac_tags(path: Path, track: Any, playlist_index: int, cover_size: str) -> None:
    tags = FLAC(path)
    tags.clear()
    tags["title"] = track.title or str(track.id)

    artists = [artist.name for artist in track.artists if getattr(artist, "name", None)]
    if artists:
        tags["artist"] = artists

    album = track.albums[0] if track.albums else None
    if album and album.title:
        tags["album"] = album.title
    if album and album.genre:
        tags["genre"] = album.genre
    if album and (album.year or album.release_date):
        tags["date"] = str(album.release_date or album.year)

    track_position = getattr(album, "track_position", None) if album else None
    tags["tracknumber"] = str(getattr(track_position, "index", None) or playlist_index)
    if track_position and getattr(track_position, "volume", None):
        tags["discnumber"] = str(track_position.volume)

    cover = download_cover_bytes(track, cover_size)
    if cover:
        picture = Picture()
        picture.type = 3
        picture.mime = "image/jpeg"
        picture.desc = "Cover"
        picture.data = cover
        tags.clear_pictures()
        tags.add_picture(picture)

    tags.save()


def download_cover_bytes(track: Any, cover_size: str) -> bytes | None:
    try:
        if getattr(track, "cover_uri", None):
            return track.download_cover_bytes(cover_size)
        if getattr(track, "og_image", None):
            return track.download_og_image_bytes(cover_size)
    except Exception as exc:
        print(f"Warning: could not embed cover for {display_track(track)}: {exc}", file=sys.stderr)
    return None
