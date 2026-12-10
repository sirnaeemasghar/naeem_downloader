"""Download jobs, their on-disk state, and the HTTP transfer engine."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass, field, replace
from itertools import count
from pathlib import Path
from threading import Event, Lock
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


CHUNK_SIZE = 256 * 1024
PUBLISH_LOCK = Lock()


class Paused(Exception):
    pass


def web_url(value: str) -> str:
    value = value.strip()
    parsed = urlsplit(value)
    if parsed.scheme == "magnet":
        hashes = parse_qs(parsed.query).get("xt", [])
        if not any(re.fullmatch(r"urn:btih:(?:[0-9a-f]{40}|[a-z2-7]{32})", item, re.IGNORECASE) for item in hashes):
            raise ValueError("Enter a BitTorrent magnet link containing a v1 info hash.")
        return "magnet:" + value.split(":", 1)[1]
    if parsed.scheme == "file" and not parsed.netloc and parsed.path.lower().endswith(".torrent"):
        return value
    if parsed.scheme not in {"http", "https", "ftp"} or not parsed.hostname:
        raise ValueError("Enter a magnet, HTTP, HTTPS, or FTP link.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs with embedded usernames or passwords are unsupported.")
    return value


def safe_name(value: str) -> str:
    original = re.sub(r"[\\/:\x00-\x1f\x7f]", "_", value).strip(" .")
    name = original or "Download"
    return name.encode("utf-8")[:200].decode("utf-8", errors="ignore")


def name_from_url(url: str) -> str:
    path = urlsplit(url)
    if path.scheme == "magnet":
        return safe_name(parse_qs(path.query).get("dn", ["Torrent"])[0])
    return safe_name(unquote(path.path.rsplit("/", 1)[-1]) or path.hostname or "")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, prefix=".naeemdl-", encoding="utf-8", delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@dataclass
class Job:
    url: str
    folder: str
    name: str
    id: str = field(default_factory=lambda: uuid4().hex)
    state: str = "Queued"
    received: int = 0
    total: int | None = None
    path: str = ""
    error: str = ""
    created: float = field(default_factory=time.time)
    kind: str = "Auto"
    media: dict | None = None
    github: dict | None = None
    input_path: str = ""
    checksum: str = ""
    torrent_private: bool = False

    @property
    def partial(self) -> Path:
        return Path(self.folder) / f".naeemdl-{self.id}.part"

    @property
    def metadata(self) -> Path:
        return self.partial.with_suffix(".json")

    @property
    def source(self) -> str:
        return "BitTorrent" if source_kind(self.url, self.kind) == "Torrent" else urlsplit(self.url).hostname or ""


def read_jobs(path: Path) -> list[Job]:
    if not path.exists():
        return []
    jobs = []
    for item in json.loads(path.read_text(encoding="utf-8")):
        if not isinstance(item, dict):
            raise ValueError("Invalid download history entry.")
        item.pop("torrent_host", None)
        item.pop("torrent_remote", None)
        job = Job(**item)
        if job.state in {"Downloading", "Pausing", "Queued", "Checking formats", "Choose format"}:
            job.state = "Paused"
        jobs.append(job)
    return jobs


def save_jobs(path: Path, jobs: list[Job]) -> None:
    write_json(path, [asdict(job) for job in jobs])


def read_resume(job: Job) -> tuple[int, str]:
    try:
        record = json.loads(job.metadata.read_text(encoding="utf-8"))
        return job.partial.stat().st_size, record["validator"]
    except (OSError, ValueError, KeyError, TypeError):
        return 0, ""


def existing_or_new(folder: Path, name: str) -> Path:
    path = folder / name
    candidate = path
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        counter += 1
    return candidate


def open_download(url, headers, timeout, github_token=""):
    request = Request(url, headers=headers)
    parsed = urlsplit(url)
    if github_token and parsed.scheme == "https" and parsed.hostname == "api.github.com":
        request.add_unredirected_header("Authorization", f"Bearer {github_token}")
    return urlopen(request, timeout=timeout)


def download(
    job: Job, stop: Event, progress: Callable[[int, int | None, float], None],
    request_headers: dict | None = None, github_token: str = "",
) -> tuple[Path, int]:
    if stop.is_set():
        raise Paused()

    folder = Path(job.folder)
    folder.mkdir(parents=True, exist_ok=True)
    offset, validator = read_resume(job) if urlsplit(job.url).scheme != "ftp" else (0, "")
    headers = {"User-Agent": "NaeemDL-Desktop", "Accept-Encoding": "identity"}
    headers.update(request_headers or {})
    if offset and validator:
        headers.update({"Range": f"bytes={offset}-", "If-Range": validator})

    try:
        response = open_download(job.url, headers, 15, github_token)
    except HTTPError as error:
        if error.code != 416 or "Range" not in headers:
            raise
        error.close()
        del headers["Range"], headers["If-Range"]
        response = open_download(job.url, headers, 15, github_token)

    with response:
        if stop.is_set():
            raise Paused()
        resumed = getattr(response, "status", None) == 206
        content_range = response.headers.get("Content-Range", "")
        if resumed:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", content_range)
            if (
                not offset or not validator or not match
                or int(match[1]) != offset or not offset <= int(match[2]) < int(match[3])
            ):
                raise OSError("The server returned an unexpected byte range.")
            total = int(match[3])
        else:
            offset = 0
            length = response.headers.get("Content-Length", "")
            total = int(length) if length.isdigit() else None

        etag = response.headers.get("ETag", "")
        current_validator = (
            etag if etag and not etag.startswith("W/") else response.headers.get("Last-Modified", "")
        )
        if resumed and current_validator and current_validator != validator:
            raise OSError("The server changed the file during resume.")
        if resumed and not current_validator:
            current_validator = validator
        suggested = response.headers.get_filename()
        name = safe_name(suggested) if suggested and job.name == name_from_url(job.url) else job.name
        received = previous = offset
        last_report = time.monotonic()
        with job.partial.open("ab" if resumed else "wb") as handle:
            write_json(job.metadata, {"validator": current_validator})
            progress(received, total, 0)
            while not stop.is_set():
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                received += len(chunk)
                now = time.monotonic()
                if now - last_report >= 0.25:
                    progress(received, total, (received - previous) / (now - last_report))
                    last_report, previous = now, received
            handle.flush()
            os.fsync(handle.fileno())

        if stop.is_set():
            raise Paused()
        if total is not None and total != received:
            raise OSError("The connection closed before the complete file was received.")

    with PUBLISH_LOCK:
        destination = existing_or_new(folder, name)
        job.partial.replace(destination)
    try:
        job.metadata.unlink(missing_ok=True)
    except OSError:
        pass
    return destination, received


MOUNT = Path("/content/drive")
DRIVE = MOUNT / "MyDrive"
APP_NAME = "NaeemDL"
TORRENTS = "Torrents"
DIRECT_LINKS = "Direct Links"
YOUTUBE = "Youtube"
GITHUB = "Github"
DRIVE_FOLDERS = (TORRENTS, DIRECT_LINKS, YOUTUBE, GITHUB)
DESTINATION = DRIVE / APP_NAME
GITHUB_MODES = {"GitHub", "GitHubRelease", "GitHubLatest", "GitHubAll"}
FILE_TOOLS = {"Checksum", "Zip"}


def source_kind(url, selected):
    parsed = urlsplit(url)
    if selected in FILE_TOOLS:
        return selected
    if parsed.scheme in {"magnet", "file"}:
        return "Torrent"
    if selected != "Auto":
        return selected
    if parsed.scheme == "ftp":
        return "Direct"
    if parsed.path.lower().endswith(".torrent"):
        return "Torrent"
    host = parsed.hostname or ""
    parts = [part for part in parsed.path.split("/") if part]
    if host == "github.com":
        if len(parts) == 2:
            return "GitHub"
        if parts[2:4] == ["releases", "tag"]:
            return "GitHubRelease"
        if parts[2:] == ["releases", "latest"]:
            return "GitHubLatest"
        if parts[2:] == ["releases"]:
            return "GitHubAll"
    if youtube_host(host):
        return "Video"
    if parsed.path.lower().endswith((".m3u8", ".mpd")):
        return "Video"
    return "Direct"


def youtube_host(host):
    return host in {"youtu.be", "youtube.com"} or host.endswith(".youtube.com")


def download_folder(job: Job) -> str:
    host = job.source
    if job.kind in GITHUB_MODES or host in {"github.com", "githubusercontent.com"} or host.endswith(
        (".github.com", ".githubusercontent.com")
    ):
        return GITHUB
    return YOUTUBE if youtube_host(host) else DIRECT_LINKS


def github_repo(url):
    parsed = urlsplit(url)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parsed.hostname != "github.com":
        raise ValueError("Enter a public GitHub repository or release-tag URL.")
    owner, repository = parts[:2]
    repository = repository.removesuffix(".git")
    if (
        not re.fullmatch(r"[A-Za-z0-9-]+", owner)
        or not re.fullmatch(r"[A-Za-z0-9_.-]+", repository)
        or repository in {".", ".."}
    ):
        raise ValueError("Enter a valid GitHub owner and repository name.")
    return owner, repository, parts[2:]


def github_source(url, authenticated=False):
    owner, repository, path = github_repo(url)
    api = f"https://api.github.com/repos/{owner}/{repository}"
    parts = [owner, repository, *path]
    if parts[2:4] == ["releases", "tag"] and len(parts) >= 5:
        tag = unquote("/".join(parts[4:]))
        ref = quote(tag, safe="")
        address = f"{api}/zipball/{ref}" if authenticated else f"https://github.com/{owner}/{repository}/archive/refs/tags/{ref}.zip"
        return address, f"{repository}-{tag}.zip"
    if len(parts) == 2:
        address = f"{api}/zipball" if authenticated else f"https://github.com/{owner}/{repository}/archive/HEAD.zip"
        return address, f"{repository}.zip"
    raise ValueError("Use a repository homepage or release-tag URL. Paste individual asset URLs in Direct mode.")


@dataclass(frozen=True)
class RepositoryFile:
    url: str
    name: str
    folder: Path
    optional: bool = False
    accept: str = ""


def github_json(url, token=""):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "NaeemDL-Desktop"}
    with open_download(url, headers, 30, token) as response:
        return json.load(response)


def github_files(job, target, api, repository, route, token=""):
    options = job.github or {}
    include_source = options.get("source", True)
    include_assets = options.get("assets", True)
    files = []

    if job.kind == "GitHub":
        url, name = github_source(job.url, authenticated=bool(token))
        if job.name != name_from_url(job.url):
            name = job.name
        files.append(RepositoryFile(url, name, target))
    else:
        releases = []
        if job.kind == "GitHubRelease":
            if route[:2] != ["releases", "tag"] or len(route) < 3:
                raise ValueError("Paste the GitHub URL for a specific release tag.")
            tag = quote(unquote("/".join(route[2:])), safe="")
            releases.append(github_json(f"{api}/releases/tags/{tag}", token))
        elif job.kind == "GitHubLatest":
            try:
                releases.append(github_json(f"{api}/releases/latest", token))
            except HTTPError as error:
                if error.code != 404:
                    raise
                error.close()
        else:
            for page in count(1):
                batch = github_json(f"{api}/releases?per_page=100&page={page}", token)
                releases.extend(batch)
                if len(batch) < 100:
                    break
        for release in releases:
            tag = safe_name(release.get("tag_name") or "release")
            folder = target / "Releases" / tag
            if include_assets:
                for asset in release.get("assets", []):
                    use_api = token and asset.get("url")
                    url = asset["url"] if use_api else asset.get("browser_download_url")
                    if url:
                        files.append(RepositoryFile(
                            url, asset.get("name") or "Asset", folder / "Assets",
                            accept="application/octet-stream" if use_api else "",
                        ))
            if include_source:
                for key, extension in (("zipball_url", "zip"), ("tarball_url", "tar.gz")):
                    if release.get(key):
                        files.append(RepositoryFile(
                            release[key], f"{repository}-{tag}.{extension}", folder / "Source",
                        ))
        if not files and include_source and job.kind == "GitHubLatest":
            repo_url = "https://github.com" + urlsplit(api).path.removeprefix("/repos")
            archive, name = github_source(repo_url, authenticated=bool(token))
            files.append(RepositoryFile(archive, name, target))

    for name, path in (("README.md", "readme"), ("LICENSE", "license")):
        if options.get(path):
            files.append(RepositoryFile(
                f"{api}/{path}", name, target, optional=True, accept="application/vnd.github.raw+json",
            ))
    return files


def github_download(job, emit):
    owner, repo, route = github_repo(job.url)
    api = f"https://api.github.com/repos/{owner}/{repo}"
    metadata = DESTINATION / GITHUB / ".naeemdl"
    target = DESTINATION / GITHUB / safe_name(f"{owner}-{repo}")
    emit("phase", message="Resolving GitHub files on Colab…")
    token = ""
    if (job.github or {}).get("auth"):
        token_file = metadata / "github_token.txt"
        if token_file.is_file():
            token = next((line.strip() for line in token_file.read_text().splitlines()
                          if line.strip() and not line.lstrip().startswith("#")), "")
        if not token or any(character.isspace() for character in token):
            raise ValueError(f"Save a GitHub token in {APP_NAME}/{GITHUB}/.naeemdl/github_token.txt on Drive first.")
    files = github_files(job, target, api, repo, route, token)
    if not files:
        raise OSError("GitHub returned no files for the selected release options.")
    state = metadata / f"{job.id}-github.json"
    receipts = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}
    published = []
    size = 0
    for index, file in enumerate(files, 1):
        name = safe_name(file.name)
        web_url(file.url)
        file_id = hashlib.sha256(f"{job.id}\0{file.url}\0{file.folder}\0{name}".encode()).hexdigest()[:32]
        receipt = receipts.get(file_id)
        path = Path(receipt["path"]) if receipt else None
        if not path or path.parent != file.folder or not path.is_file() or path.stat().st_size != receipt["size"]:
            emit("phase", message=f"GitHub file {index} of {len(files)} · {name}")
            child = replace(job, id=file_id, url=file.url, name=name, folder=str(file.folder))
            try:
                path, file_size = download(child, Event(), lambda got, total, speed: emit(
                    "progress", received=got, total=total, speed=speed,
                ), request_headers={"Accept": file.accept} if file.accept else None, github_token=token)
            except HTTPError as error:
                if error.code == 404 and file.optional:
                    error.close()
                    continue
                raise
            receipts[file_id] = {"path": str(path), "size": file_size}
            write_json(state, receipts)
        size += receipts[file_id]["size"]
        published.append(path)
    if not published:
        raise OSError("None of the selected GitHub files were available.")
    return published[0] if len(published) == 1 else target, size


def file_tool(job, emit):
    source = Path(job.input_path).resolve(strict=True)
    root = DESTINATION.resolve()
    if source == root or not source.is_relative_to(root):
        raise ValueError(f"Select a completed file or folder inside {APP_NAME}.")
    if job.kind == "Checksum":
        if not source.is_file():
            raise ValueError("Choose an individual file to calculate its SHA-256.")
        total = source.stat().st_size
        hasher = hashlib.sha256()
        received = 0
        last_report = time.monotonic()
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                hasher.update(chunk)
                received += len(chunk)
                now = time.monotonic()
                if now - last_report >= 0.4:
                    emit("progress", received=received, total=total, speed=0)
                    last_report = now
        return source, total, hasher.hexdigest()

    archive_dir = source.parent
    if source.is_file():
        files = [source]
    else:
        files = [
            path for path in source.rglob("*") if path.is_file() and not path.is_symlink()
            and not any(part.startswith(".naeemdl") for part in path.relative_to(source).parts)
        ]
    if not files:
        raise ValueError("There are no files to archive in that folder.")
    partial = archive_dir / f".naeemdl-{job.id}.zip.part"
    target = existing_or_new(archive_dir, safe_name(source.name + ".zip"))
    total = sum(path.stat().st_size for path in files)
    received = 0
    try:
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(source.parent))
                received += path.stat().st_size
                emit("progress", received=received, total=total, speed=0)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target, target.stat().st_size, ""


def media_options(job, emit):
    if importlib.util.find_spec("yt_dlp") is None or importlib.util.find_spec("yt_dlp_ejs") is None:
        emit("phase", message="Installing the media downloader on Colab…")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "yt-dlp[default]"],
            check=True, timeout=120, stdout=subprocess.DEVNULL,
        )
        importlib.invalidate_caches()
    runtimes = {"deno": {}, "node": {}}
    if youtube_host(job.source):
        deno = shutil.which("deno")
        node = shutil.which("node")
        node_version = subprocess.check_output([node, "--version"], text=True, timeout=10) if node else ""
        if not deno and not re.match(r"v(2[2-9]|[3-9]\d|\d{3,})\.", node_version):
            install_root = Path(tempfile.gettempdir()) / "naeemdl-colab-tools"
            executable = install_root / "node_modules" / ".bin" / "deno"
            if not executable.exists():
                npm = shutil.which("npm")
                if not npm:
                    raise OSError("This Colab runtime needs Deno or Node 22+ for YouTube downloads.")
                emit("phase", message="Installing the JavaScript runtime for YouTube on Colab…")
                subprocess.run(
                    [npm, "install", "--prefix", str(install_root), "--no-audit", "--no-fund", "deno"],
                    check=True, timeout=120, stdout=subprocess.DEVNULL,
                )
            runtimes["deno"] = {"path": str(executable)}
    return {"quiet": True, "noprogress": True, "js_runtimes": runtimes}


def media_formats(job, emit):
    options = media_options(job, emit)
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    # Inspect a representative item instead of extracting every playlist entry.
    options.update({"playlist_items": "1", "lazy_playlist": True})
    with YoutubeDL(options) as engine:
        try:
            info = engine.extract_info(job.url, download=False)
        except DownloadError as error:
            raise OSError(str(error)) from error
        entries = info.get("entries")
        item = next((entry for entry in entries if entry), None) if entries is not None else info
        if not item:
            raise OSError("The first playlist item is unavailable.")
        formats = []
        for row in item.get("formats") or [item]:
            format_id = str(row.get("format_id") or "")
            extension = str(row.get("ext") or "")
            video = row.get("vcodec") not in {None, "none"} or bool(row.get("height"))
            audio = row.get("acodec") not in {None, "none"}
            if (not video and not audio) or row.get("has_drm"):
                continue
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", format_id):
                continue
            if not re.fullmatch(r"[a-zA-Z0-9]{1,12}", extension):
                continue
            formats.append({
                "id": format_id, "ext": extension, "video": video, "audio": audio,
                "height": row.get("height"), "fps": row.get("fps"), "abr": row.get("abr"),
                "size": row.get("filesize") or row.get("filesize_approx"),
                "note": str(row.get("format_note") or row.get("language") or "")[:80],
            })
        if not formats:
            raise OSError("This source did not expose any downloadable audio or video formats.")
        return {
            "title": str(info.get("title") or item.get("title") or job.name)[:200],
            "sample": str(item.get("title") or job.name)[:200],
            "playlist": entries is not None, "formats": formats,
        }


VIDEO_OUTPUTS = {"video", "silent"}
AUDIO_CODECS = {"mp3", "m4a", "opus", "wav", "flac"}


def media_selection(row, output, playlist, first_only=False, title=""):
    """Build a yt-dlp selector without an unbounded fallback for a chosen quality."""
    audio_conversion = output in AUDIO_CODECS
    merge = None
    if row is None:
        selector = {"video": "bv+ba/b", "silent": "bv", "audio": "ba"}.get(output, "ba/b")
    else:
        ext, format_id = row["ext"], row["id"]
        # Use a format-ID filter so reserved words in format IDs cannot become selectors.
        exact = f'b*[format_id="{format_id}"]'
        if playlist and not first_only and row["video"] and row["height"]:
            cap = f"[height<={int(row['height'])}][ext={ext}]"
            audio = {"mp4": "ba[ext=m4a]", "webm": "ba[ext=webm]"}.get(ext, "ba")
            selector = f"bv{cap}+{audio}/b{cap}" if output == "video" else f"bv{cap}"
        elif playlist and not first_only and not row["video"]:
            limit = f"[abr<={row['abr']:g}]" if row["abr"] else ""
            selector = f"ba[ext={ext}]{limit}"
        elif output == "video" and not row["audio"]:
            audio = {"mp4": "ba[ext=m4a]", "webm": "ba[ext=webm]"}.get(ext, "ba")
            selector = f"{exact}+{audio}"
        else:
            selector = exact
        if output == "video" and ext in {"mp4", "webm"}:
            merge = ext
    return {
        "selector": selector, "codec": output if audio_conversion else None,
        "merge": merge, "playlist_title": title if playlist and not first_only else "",
        "first_only": first_only,
    }


def media_download(job, emit):
    if not job.media or not job.media.get("selector"):
        raise ValueError("Choose an audio or video format before downloading.")
    options = media_options(job, emit)
    from yt_dlp import YoutubeDL
    from yt_dlp.postprocessor.common import PostProcessor
    from yt_dlp.utils import DownloadError

    if not shutil.which("ffmpeg"):
        emit("phase", message="Installing FFmpeg on Colab…")
        for arguments in (["update", "-qq"], ["install", "-y", "-qq", "ffmpeg"]):
            subprocess.run(["apt-get", *arguments], check=True, timeout=120, stdout=subprocess.DEVNULL)

    target = Path(job.folder)
    if job.media["playlist_title"]:
        target /= safe_name(job.media["playlist_title"])
    target.mkdir(parents=True, exist_ok=True)
    working = target / (".naeemdl-" + job.id)
    working.mkdir(exist_ok=True)
    files = []
    last_event = 0

    def hook(data):
        nonlocal last_event
        now = time.monotonic()
        if data["status"] == "downloading" and now - last_event >= 0.4:
            emit(
                "progress", received=data.get("downloaded_bytes") or 0,
                total=data.get("total_bytes") or data.get("total_bytes_estimate"),
                speed=data.get("speed") or 0,
            )
            last_event = now
        elif data["status"] == "finished":
            emit("phase", message="Processing media on Colab…")

    class RecordFile(PostProcessor):
        def run(self, info):
            if info.get("filepath"):
                files.append(Path(info["filepath"]))
            return [], info

    options.update({
        "outtmpl": str(working / "%(title).140B [%(id)s].%(ext)s"),
        "restrictfilenames": True,
        "progress_hooks": [hook], "continuedl": True,
        "format": job.media["selector"],
    })
    if job.media["merge"]:
        options["merge_output_format"] = job.media["merge"]
    if job.media["first_only"]:
        options["playlist_items"] = "1"
    if job.media["codec"]:
        options["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": job.media["codec"]}]
    with YoutubeDL(options) as engine:
        engine.add_post_processor(RecordFile(engine), when="after_move")
        try:
            engine.download([job.url])
        except DownloadError as error:
            raise OSError(str(error)) from error

    final_files = list(dict.fromkeys(path for path in files if path.is_file()))
    if not final_files:
        raise OSError("Colab did not produce a media file.")
    published = []
    for file in final_files:
        name = safe_name(file.name)
        if len(final_files) == 1 and job.name != name_from_url(job.url):
            name = safe_name(Path(job.name).stem + file.suffix)
        destination = existing_or_new(target, name)
        file.replace(destination)
        published.append(destination)
    if not any(working.iterdir()):
        working.rmdir()
    size = sum(file.stat().st_size for file in published)
    return published[0] if len(published) == 1 else target, size


def run_colab_job(payload, marker, inspect_formats=False):
    def emit(event, **fields):
        print(marker + json.dumps({"event": event, **fields}), flush=True)

    try:
        if not os.path.ismount(MOUNT) or not DRIVE.is_dir():
            emit("disconnected", message="Google Drive is no longer mounted. Connect Drive again.")
            return
        job = Job(**json.loads(payload))
        web_url(job.url)
        if not re.fullmatch(r"[a-f0-9]{32}", job.id):
            raise ValueError("Invalid download ID.")
        job.kind = source_kind(job.url, job.kind)
        if job.kind == "Torrent":
            raise ValueError("Torrent jobs must use the aria2 worker.")
        if inspect_formats:
            emit("formats", **media_formats(job, emit))
            return
        job.name = safe_name(job.name)
        checksum = ""
        if job.kind in FILE_TOOLS:
            path, size, checksum = file_tool(job, emit)
        elif job.kind in GITHUB_MODES:
            path, size = github_download(job, emit)
        else:
            job.folder = str(DESTINATION / download_folder(job))
            if job.kind in {"Video", "Audio"}:
                emit("phase", message="Resolving media on Colab…")
                path, size = media_download(job, emit)
            else:
                path, size = download(job, Event(), lambda got, total, speed: emit(
                    "progress", received=got, total=total, speed=speed,
                ))
        emit("completed", name=path.name, path=str(path), size=size, checksum=checksum)
    except HTTPError as error:
        if error.code == 401 and job.kind in GITHUB_MODES:
            if (job.github or {}).get("auth"):
                emit("failed", message="GitHub rejected the saved token (HTTP 401). Replace it with a valid token that can read this repository.")
            else:
                emit("failed", message="GitHub returned HTTP 401. Public archives should work without a token. For private repositories, enable a token with read access.")
        else:
            emit("failed", message=f"The source returned HTTP {error.code}.")
    except (OSError, ValueError) as error:
        detail = re.sub(r"https?://\S+", "the source URL", str(error))
        emit("failed", message=detail[:480] or "Colab could not finish the download.")
    except Exception:
        emit("failed", message="Colab could not process this source. Check the URL or try another source mode.")
