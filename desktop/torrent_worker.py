"""Run aria2 on Colab with Google Drive as the torrent output directory."""

import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener, urlopen


MAX_DESCRIPTOR = 16 * 1024 * 1024
MOUNT = Path("/content/drive")
DRIVE = MOUNT / "MyDrive"
LOCAL_HTTP = build_opener(ProxyHandler({}))


def safe_folder(name):
    value = re.sub(r"[\\/:\x00-\x1f\x7f]", "_", name).strip(" .")
    return (value or "Torrent").encode()[:150].decode(errors="ignore")


def save_record(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    temporary.replace(path)


def close_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def rpc(port, secret, method, *args):
    data = json.dumps({
        "jsonrpc": "2.0", "id": "naeemdl", "method": "aria2." + method,
        "params": ["token:" + secret, *args],
    }).encode()
    request = Request(f"http://127.0.0.1:{port}/jsonrpc", data, {"Content-Type": "application/json"})
    with LOCAL_HTTP.open(request, timeout=4) as response:
        result = json.load(response)
    if "error" in result:
        raise OSError(result["error"].get("message", "aria2 rejected the request."))
    return result["result"]


def payload_files(status, directory):
    files = {}
    for item in status.get("files", []):
        if item.get("selected") == "false":
            continue
        path = Path(item["path"]).resolve(strict=True)
        relative = path.relative_to(directory).as_posix()
        length = int(item["length"])
        if not path.is_file() or path.stat().st_size != length:
            raise OSError("aria2 reported a torrent file that is missing or incomplete.")
        files[relative] = length
    if not files:
        raise OSError("aria2 completed without reporting any downloadable files.")
    return files


def download_torrent(executable, source, encoded_descriptor, private, directory, workspace, lock_fd, emit):
    descriptor = workspace / "source.torrent"
    parsed = urlsplit(source)
    if parsed.scheme == "magnet":
        hashes = parse_qs(parsed.query).get("xt", [])
        if not any(re.fullmatch(r"urn:btih:(?:[a-f0-9]{40}|[a-z2-7]{32})", value, re.I) for value in hashes):
            raise ValueError("aria2 needs a magnet with a BitTorrent v1 info hash.")
    elif not descriptor.exists():
        if encoded_descriptor:
            data = base64.b64decode(encoded_descriptor, validate=True)
        elif parsed.scheme in {"http", "https"} and parsed.hostname:
            if parsed.username is not None or parsed.password is not None:
                raise ValueError("Use a torrent URL without a username or password.")
            emit("phase", message="Fetching the torrent descriptor on Colab…")
            with urlopen(source, timeout=20) as response:
                if urlsplit(response.geturl()).scheme not in {"http", "https"}:
                    raise ValueError("The torrent descriptor redirected away from HTTP or HTTPS.")
                data = response.read(MAX_DESCRIPTOR + 1)
        else:
            raise ValueError("Select a .torrent file or paste an HTTP or HTTPS torrent link.")
        if len(data) > MAX_DESCRIPTOR or not data.startswith(b"d"):
            raise ValueError("Colab did not receive a valid .torrent descriptor under 16 MiB.")
        partial_descriptor = workspace / "source.torrent.part"
        partial_descriptor.write_bytes(data)
        partial_descriptor.replace(descriptor)

    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    secret = secrets.token_urlsafe(32)
    peer_port = str(20000 + secrets.randbelow(35000))
    enabled = "false" if private else "true"
    arguments = [
        executable, "--no-conf=true", "--enable-rpc=true", "--rpc-listen-all=false",
        "--rpc-allow-origin-all=false", f"--rpc-listen-port={port}", f"--rpc-secret={secret}",
        f"--stop-with-process={os.getpid()}", "--rpc-save-upload-metadata=false",
        f"--dir={directory}", f"--listen-port={peer_port}", f"--dht-listen-port={peer_port}",
        "--continue=true", "--check-integrity=true", "--allow-overwrite=false",
        "--auto-file-renaming=false", "--auto-save-interval=5", "--file-allocation=none",
        "--seed-time=0", "--seed-ratio=0", "--bt-hash-check-seed=false", "--bt-enable-lpd=false",
        f"--enable-peer-exchange={enabled}", f"--enable-dht={enabled}", "--enable-dht6=false",
        "--bt-save-metadata=false", "--bt-load-saved-metadata=false", "--console-log-level=warn",
    ]
    emit("phase", message="Waiting for torrent peers on Colab…")
    with subprocess.Popen(
        arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        pass_fds=(lock_fd,),
    ) as process:
        try:
            for _ in range(40):
                if process.poll() is not None:
                    raise OSError("aria2 exited before its local control service was ready.")
                try:
                    rpc(port, secret, "getVersion")
                except OSError:
                    time.sleep(0.25)
                else:
                    break
            else:
                raise OSError("aria2 did not start its local control service.")

            if parsed.scheme == "magnet":
                gid = rpc(port, secret, "addUri", [source])
            else:
                gid = rpc(port, secret, "addTorrent", base64.b64encode(descriptor.read_bytes()).decode(), [])
            keys = ["status", "totalLength", "completedLength", "downloadSpeed", "errorMessage", "files", "followedBy"]
            while True:
                status = rpc(port, secret, "tellStatus", gid, keys)
                if status.get("followedBy"):
                    gid = status["followedBy"][0]
                    continue
                state = status["status"]
                if state == "complete":
                    return payload_files(status, directory)
                if state in {"error", "removed"}:
                    raise OSError(status.get("errorMessage") or "The torrent stopped before completing.")
                total = int(status.get("totalLength", 0))
                emit(
                    "progress", received=int(status.get("completedLength", 0)),
                    total=total or None, speed=int(status.get("downloadSpeed", 0)),
                )
                time.sleep(1)
        finally:
            try:
                rpc(port, secret, "shutdown")
                process.wait(timeout=8)
            except (OSError, subprocess.TimeoutExpired):
                close_process(process)



def run_colab_torrent(payload, marker, encoded_descriptor, app_name, folder):
    import fcntl

    def emit(event, **fields):
        print(marker + json.dumps({"event": event, **fields}), flush=True)

    try:
        if not os.path.ismount(MOUNT) or not DRIVE.is_dir():
            emit("disconnected", message="Google Drive is no longer mounted. Connect Drive again.")
            return

        job = json.loads(payload)
        job_id = job["id"]
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Invalid torrent job identifier.")
        drive = DRIVE.resolve()
        base = drive / app_name / folder
        name = safe_folder(job["name"])
        directory = (base / f"{name} [{job_id[:12]}]").resolve()
        workspace = (base / ".naeemdl" / job_id).resolve()
        if not directory.is_relative_to(drive) or not workspace.is_relative_to(drive):
            raise ValueError("The torrent destination must be inside the mounted Google Drive.")

        locks = Path(tempfile.gettempdir()) / "naeemdl-colab-torrent"
        locks.mkdir(mode=0o700, exist_ok=True)
        with (locks / (job_id + ".lock")).open("a") as lock:
            for _ in range(48):
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(0.25)
            else:
                raise OSError("The previous aria2 process is still closing. Retry in a moment.")

            directory.mkdir(parents=True, exist_ok=True)
            workspace.mkdir(parents=True, exist_ok=True)
            receipt = workspace / "complete.json"
            files = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
            present = files and all(
                (path := (directory / relative).resolve()).is_relative_to(directory)
                and path.is_file() and path.stat().st_size == length
                for relative, length in files.items()
            )
            if not present:
                executable = shutil.which("aria2c")
                if not executable:
                    emit("phase", message="Installing aria2 in the Colab runtime…")
                    for arguments in (["update", "-qq"], ["install", "-y", "-qq", "aria2"]):
                        subprocess.run(
                            ["apt-get", *arguments], check=True, timeout=180, stdout=subprocess.DEVNULL,
                        )
                    executable = shutil.which("aria2c")
                    if not executable:
                        raise OSError("Colab could not find aria2 after installation.")
                files = download_torrent(
                    executable, job["url"], encoded_descriptor, job.get("torrent_private", False),
                    directory, workspace, lock.fileno(), emit,
                )
                save_record(receipt, files)

            completed = directory / next(iter(files)) if len(files) == 1 else directory
            emit("completed", name=completed.name, path=str(completed), size=sum(files.values()))
    except KeyboardInterrupt:
        emit("paused")
    except Exception as error:
        message = re.sub(r"(?:https?|magnet):\S+", "[link]", str(error))[:420]
        emit("failed", message=message or "Colab could not finish the torrent.")
