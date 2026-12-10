"""Desktop client for Google's Colab CLI."""

from __future__ import annotations

import base64
import json
import re
import sys
import tempfile
import uuid
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QUrl, Signal

from .downloads import APP_NAME, DRIVE_FOLDERS, TORRENTS, Job, source_kind
from .torrent_worker import MAX_DESCRIPTOR


SESSION = "naeemdl-desktop"
CODE_PROMPT = "Enter the authorization code:"
DRIVE_PROMPT = "Press Enter after you have granted access"
JOB_STEPS = {"download", "formats"}
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
RUNTIME_MISSING = f"Session '{SESSION}' not found."


def google_consent_url(line: str) -> str:
    candidate = line.strip()
    if not candidate.startswith("https://") or any(char.isspace() for char in candidate):
        return ""
    host = urlsplit(candidate).hostname or ""
    return candidate if host == "google.com" or host.endswith(".google.com") else ""


class Command(QProcess):
    line_received = Signal(str)
    prompt_received = Signal(str)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self.pending = b""
        self.last_prompt = ""
        self.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if hasattr(self, "setUnixProcessParameters"):
            self.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("NO_COLOR", "1")
        self.setProcessEnvironment(env)
        self.readyReadStandardOutput.connect(self.read_output)

    def read_output(self, flush: bool = False) -> None:
        self.pending += bytes(self.readAllStandardOutput())
        lines = self.pending.split(b"\n")
        self.pending = b"" if flush else lines.pop()
        for value in lines:
            text = ANSI.sub("", value.decode("utf-8", errors="replace")).strip()
            if text:
                self.line_received.emit(text)
        fragment = ANSI.sub("", self.pending.decode("utf-8", errors="replace"))
        for prompt in (CODE_PROMPT, DRIVE_PROMPT):
            if prompt in fragment and prompt != self.last_prompt:
                self.last_prompt = prompt
                self.prompt_received.emit(prompt)
                break
        if len(self.pending) > 65536:
            self.pending = self.pending[-4096:]


class ColabSession(QObject):
    connection = Signal(str)
    phase = Signal(str)
    consent = Signal(str, str)
    job_progress = Signal(object, object, float)
    job_done = Signal(object)
    pause_failed = Signal(str)

    def __init__(self, storage: Path, parent: QObject, executable: Path | None = None):
        super().__init__(parent)
        self.executable = executable or Path(sys.executable).with_name("colab")
        self.config = storage / "colab-sessions.json"
        self.state = "Disconnected"
        self.step = ""
        self.command: Command | None = None
        self.pause_command: Command | None = None
        self.source_file: tempfile.TemporaryDirectory | None = None
        self.auth_url = ""
        self.marker = ""
        self.output = None
        self.detail = ""
        self.saw_missing = False
        self.cancelled = False
        self.paused = False
        self.transfer_done = False

    def set_connection(self, state: str) -> None:
        self.state = state
        self.connection.emit(state)

    def connect_drive(self) -> None:
        if self.command or self.pause_command:
            return
        self.cancelled = False
        self.set_connection("Connecting…")
        self.phase.emit("Checking your Colab connection…")
        self.start("status", "status")

    def reply(self, text: str = "") -> None:
        if self.command:
            self.command.write((text.strip() + "\n").encode())

    def cancel_connect(self) -> None:
        if self.command and self.step not in JOB_STEPS:
            self.cancelled = True
            self.command.kill()

    def cli_arguments(self, command: str, *extras: str) -> list[str]:
        return ["--config", str(self.config), command, "-s", SESSION, *extras]

    def start(self, step: str, command: str, *extras: str) -> None:
        self.step = step
        self.auth_url = ""
        self.output = None
        self.detail = ""
        self.saw_missing = False
        process = Command(self)
        self.command = process
        process.line_received.connect(self.on_line)
        process.prompt_received.connect(self.on_prompt)
        process.finished.connect(lambda code, _status: self.finish(process, code))
        process.errorOccurred.connect(lambda error: self.error(process, error))
        process.start(str(self.executable), self.cli_arguments(command, *extras))

    def error(self, process: Command, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.detail = "Google’s Colab CLI could not start. Check the desktop dependencies."
            self.finish(process, 1)

    def on_line(self, line: str) -> None:
        if line.startswith(self.marker) and self.marker:
            try:
                result = json.loads(line[len(self.marker):])
            except ValueError:
                return
            if result.get("event") == "progress":
                self.job_progress.emit(result["received"], result["total"], result["speed"])
            elif result.get("event") == "phase":
                self.phase.emit(result["message"])
            else:
                self.output = result
            return
        if self.step not in JOB_STEPS:
            url = google_consent_url(line)
            if url:
                self.auth_url = url
        lowered = line.lower()
        if RUNTIME_MISSING in line:
            self.saw_missing = True
        if not line.startswith(("File ", "See ")) and (
            "error" in lowered or "quota" in lowered or "403" in line
            or "compute unit" in lowered or "failed" in lowered or "unavailable" in lowered
        ):
            self.detail = re.sub(r"https?://\S+", "a Google endpoint", line)[:420]

    def on_prompt(self, prompt: str) -> None:
        if self.step in JOB_STEPS:
            self.detail = "Your Google session needs authorization. Connect Drive again."
            if self.command:
                self.command.closeWriteChannel()
        else:
            kind = "code" if prompt == CODE_PROMPT else "drive"
            self.consent.emit(kind, self.auth_url)

    def script(self, step: str, source: str) -> None:
        self.source_file = tempfile.TemporaryDirectory(prefix="naeemdl-colab-")
        path = Path(self.source_file.name) / "worker.py"
        path.write_text(source, encoding="utf-8")
        timeout = {"download": "0", "formats": "240"}.get(step, "90")
        self.start(step, "exec", "-f", str(path), "--timeout", timeout)

    def check_drive(self) -> None:
        self.marker = "NAEEMDL_" + uuid.uuid4().hex
        self.script(
            "verify" if self.step == "mount" else "probe",
            "import json, os\n"
            "from pathlib import Path\n"
            "my_drive = Path('/content/drive/MyDrive')\n"
            "mount = os.path.ismount(my_drive.parent) and my_drive.is_dir()\n"
            "status = {'event': 'mount', 'ready': mount}\n"
            "if mount:\n"
            "    try:\n"
            f"        for folder in {DRIVE_FOLDERS!r}:\n"
            f"            (my_drive / {APP_NAME!r} / folder).mkdir(parents=True, exist_ok=True)\n"
            "    except OSError as error:\n"
            "        status.update(ready=False, message=f'Could not create NaeemDL folders in Google Drive. {error}')\n"
            f"print({self.marker!r} + json.dumps(status), flush=True)\n",
        )

    def submit(self, job: Job, *, inspect_formats: bool = False) -> None:
        self.marker = "NAEEMDL_" + uuid.uuid4().hex
        self.paused = False
        self.transfer_done = False
        if source_kind(job.url, job.kind) == "Torrent":
            self.submit_torrent(job)
            return
        step = "formats" if inspect_formats else "download"
        self.phase.emit(
            "Fetching available formats on Colab…" if inspect_formats else "Starting the download on Colab…"
        )
        payload = json.dumps(asdict(job))
        engine = Path(__file__).with_name("downloads.py").read_text(encoding="utf-8")
        self.script(step, f"{engine}\nrun_colab_job({payload!r}, {self.marker!r}, {inspect_formats!r})\n")

    def submit_torrent(self, job: Job) -> None:
        source = job.url
        encoded = ""
        local_url = QUrl(source)
        if local_url.isLocalFile():
            path = Path(local_url.toLocalFile())
            if not path.is_file():
                raise ValueError("The .torrent file is missing. Choose it again.")
            with path.open("rb") as handle:
                data = handle.read(MAX_DESCRIPTOR + 1)
            if len(data) > MAX_DESCRIPTOR or not data.startswith(b"d"):
                raise ValueError("Choose a valid .torrent descriptor under 16 MiB.")
            encoded = base64.b64encode(data).decode()
            source = "file-descriptor"
        payload = json.dumps({
            "id": job.id, "name": job.name, "url": source, "torrent_private": job.torrent_private,
        })
        engine = Path(__file__).with_name("torrent_worker.py").read_text(encoding="utf-8")
        self.phase.emit("Starting aria2 on Colab…")
        self.script(
            "download",
            f"{engine}\nrun_colab_torrent({payload!r}, {self.marker!r}, {encoded!r}, {APP_NAME!r}, {TORRENTS!r})\n",
        )

    def finish(self, process: Command, exit_code: int) -> None:
        if self.command != process:
            return
        process.read_output(flush=True)
        process.deleteLater()
        self.command = None
        if self.source_file:
            self.source_file.cleanup()
            self.source_file = None
        if self.step in JOB_STEPS:
            self.transfer_done = True
            if not self.pause_command:
                self.finish_download(exit_code)
            return
        if self.cancelled:
            self.set_connection("Disconnected")
            self.phase.emit("Google Drive connection canceled.")
        elif self.step == "status" and self.saw_missing:
            self.phase.emit("Starting a CPU runtime on Colab…")
            self.start("start", "new")
        elif self.step == "status" and exit_code == 0:
            self.check_drive()
        elif self.step == "start" and exit_code == 0:
            self.mount()
        elif self.step == "mount" and exit_code == 0:
            self.check_drive()
        elif self.step in {"probe", "verify"} and self.output and self.output.get("ready"):
            self.phase.emit("Ready to download from Colab to Google Drive.")
            self.set_connection("Drive connected")
        elif self.step == "probe" and self.output and not self.output.get("message"):
            self.mount()
        else:
            self.set_connection("Disconnected")
            message = (self.output or {}).get("message") or self.detail
            self.phase.emit(message or "Colab could not connect to Google Drive. Try connecting again.")

    def mount(self) -> None:
        self.marker = ""
        self.phase.emit("Mounting Google Drive on Colab…")
        self.start("mount", "drivemount", "/content/drive")

    def pause(self) -> None:
        if not self.command or self.pause_command:
            return
        process = Command(self)
        self.pause_command = process
        process.prompt_received.connect(lambda _prompt: process.closeWriteChannel())
        process.finished.connect(lambda code, _status: self.finish_pause(process, code))
        process.errorOccurred.connect(
            lambda error: self.finish_pause(process, 1) if error == QProcess.ProcessError.FailedToStart else None
        )
        process.start(str(self.executable), self.cli_arguments("restart-kernel"))

    def finish_pause(self, process: Command, exit_code: int) -> None:
        if self.pause_command != process:
            return
        self.pause_command = None
        process.deleteLater()
        self.paused = exit_code == 0
        if self.transfer_done:
            self.finish_download(1)
        elif self.paused and self.command:
            self.command.kill()
        elif not self.paused:
            self.pause_failed.emit("Colab did not confirm the pause. The download may still be running.")

    def finish_download(self, exit_code: int) -> None:
        result = self.output
        if result and result.get("event") in {"completed", "formats"}:
            self.job_done.emit(result)
            return
        if self.paused:
            self.job_done.emit({"event": "paused"})
            return
        if not result or result.get("event") == "disconnected":
            self.set_connection("Disconnected")
        self.job_done.emit(result or {
            "event": "failed",
            "message": self.detail or f"Colab closed the job before confirming completion (exit {exit_code}).",
        })
