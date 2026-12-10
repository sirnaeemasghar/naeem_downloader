"""Native Windows setup screen for the WSL-backed NaeemDL app."""

from __future__ import annotations

import ctypes
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .downloads import APP_NAME


LOGO = Path(__file__).with_name("assets") / "naeemdl.png"
DISTRO = "Ubuntu"
WSL_STYLE = """
QWidget { background: #141922; color: #e4eaf3; font-size: 13px; }
QLabel { background: transparent; }
QLabel#title { color: #f5f8fd; font-size: 27px; font-weight: 700; }
QLabel#muted { color: #9daac0; }
QLabel#step { color: #f2f6ff; font-size: 15px; font-weight: 650; }
QFrame#card { background: #1b2330; border: 1px solid #29364a; border-radius: 10px; }
QPushButton {
    padding: 9px 13px; color: #e3ebf9; border: 1px solid #36465e;
    background: #253145; border-radius: 7px; font-weight: 600;
}
QPushButton:hover { background: #31415b; }
QPushButton:disabled { color: #8291a9; background: #1e2837; border-color: #2c3748; }
QPushButton#primary { background: #82acff; border-color: #82acff; color: #101a2c; }
QPushButton#primary:hover { background: #a3c3ff; border-color: #a3c3ff; }
"""


def decode_wsl(data: bytes) -> str:
    if b"\x00" in data:
        try:
            return data.decode("utf-16-le", errors="replace").replace("\ufeff", "")
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace").replace("\x00", "")


def run_wsl(arguments: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["wsl.exe", *arguments],
        capture_output=True,
        timeout=timeout,
        check=False,
    )


class WindowsSetupWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} setup")
        self.setWindowIcon(QIcon(str(LOGO)))
        self.setMinimumSize(760, 690)
        self.resize(820, 720)
        self.repo_root = Path(__file__).resolve().parent.parent
        self.has_wsl = False
        self.has_ubuntu = False
        self.ubuntu_uses_wsl2 = False
        self.distro_name = DISTRO
        self.runtime_ready = False
        self.wslg_supported = sys.getwindowsversion().build >= 19044
        self.build_window()
        self.refresh()

    def build_window(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(15)

        masthead = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(str(LOGO)).pixmap(104, 104))
        masthead.addWidget(logo)
        brand = QVBoxLayout()
        brand.addWidget(QLabel("NaeemDL setup", objectName="title"))
        brand.addWidget(QLabel("Windows uses Ubuntu on WSL 2 to run the Colab CLI.", objectName="muted"))
        brand.addWidget(QLabel("By Naeem Asghar", objectName="muted"))
        masthead.addLayout(brand, 1)
        layout.addLayout(masthead)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        layout.addWidget(self.status)

        self.install_card, install_layout = self.step_card("1", "Install WSL 2 and Ubuntu")
        self.install_detail = QLabel("This installs the Windows Linux feature and Ubuntu.")
        self.install_detail.setWordWrap(True)
        self.install_detail.setObjectName("muted")
        install_layout.addWidget(self.install_detail)
        self.install_button = QPushButton("Install WSL 2 + Ubuntu", objectName="primary")
        self.install_button.clicked.connect(self.install_wsl)
        install_layout.addWidget(self.install_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.install_card)

        self.ubuntu_card, ubuntu_layout = self.step_card("2", "Finish Ubuntu setup")
        self.ubuntu_detail = QLabel("Open Ubuntu once to complete its first-run account setup.")
        self.ubuntu_detail.setWordWrap(True)
        self.ubuntu_detail.setObjectName("muted")
        ubuntu_layout.addWidget(self.ubuntu_detail)
        self.ubuntu_button = QPushButton("Open Ubuntu")
        self.ubuntu_button.clicked.connect(self.open_ubuntu)
        ubuntu_layout.addWidget(self.ubuntu_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.ubuntu_card)

        self.runtime_card, runtime_layout = self.step_card("3", "Install the NaeemDL runtime")
        self.runtime_detail = QLabel(
            "NaeemDL copies its source into Ubuntu, then installs Python, Qt, the Colab CLI, and keyring support."
        )
        self.runtime_detail.setWordWrap(True)
        self.runtime_detail.setObjectName("muted")
        runtime_layout.addWidget(self.runtime_detail)
        self.runtime_button = QPushButton("Install or update runtime")
        self.runtime_button.clicked.connect(self.install_runtime)
        runtime_layout.addWidget(self.runtime_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.runtime_card)

        footer = QHBoxLayout()
        self.verify_button = QPushButton("Verify setup")
        self.verify_button.clicked.connect(self.refresh)
        footer.addWidget(self.verify_button)
        footer.addStretch()
        self.launch_button = QPushButton("Launch NaeemDL", objectName="primary")
        self.launch_button.clicked.connect(self.launch_app)
        footer.addWidget(self.launch_button)
        layout.addLayout(footer)

        self.setCentralWidget(page)

    @staticmethod
    def step_card(number: str, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 14)
        layout.setSpacing(8)
        layout.addWidget(QLabel(f"{number}.  {title}", objectName="step"))
        return card, layout

    def distro_status(self) -> tuple[bool, bool, bool]:
        if not shutil.which("wsl.exe"):
            return False, False, False
        try:
            result = run_wsl(["--list", "--verbose"])
        except (OSError, subprocess.TimeoutExpired):
            return False, False, False
        output = decode_wsl(result.stdout + result.stderr)
        if result.returncode != 0:
            lowered = output.lower()
            if "no installed distribution" in lowered or "no distributions are installed" in lowered:
                return True, False, False
            return False, False, False
        ubuntu_line = next(
            (line.strip().lstrip("*").strip() for line in output.splitlines()
             if line.strip().lstrip("*").strip().lower().startswith("ubuntu")),
            "",
        )
        if not ubuntu_line:
            return True, False, False
        self.distro_name = ubuntu_line.split()[0]
        return True, True, ubuntu_line.split()[-1] == "2"

    def runtime_status(self) -> str:
        command = (
            "if [ ! -x \"$HOME/NaeemDL/.venv/bin/python\" ] || "
            "! \"$HOME/NaeemDL/.venv/bin/python\" -c 'import PySide6.QtWidgets, colab_cli.cli' "
            ">/dev/null 2>&1 || ! command -v dbus-run-session >/dev/null || "
            "! command -v gnome-keyring-daemon >/dev/null || ! command -v wslview >/dev/null; then "
            "printf NAEEMDL_RUNTIME_MISSING; "
            "elif [ -n \"${DISPLAY:-}${WAYLAND_DISPLAY:-}\" ]; then "
            "printf NAEEMDL_RUNTIME_READY; "
            "else printf NAEEMDL_WSLG_MISSING; fi"
        )
        try:
            result = run_wsl([
                "--distribution", self.distro_name, "--exec", "bash", "-lc", command,
            ], timeout=12)
        except (OSError, subprocess.TimeoutExpired):
            return "UNKNOWN"
        output = decode_wsl(result.stdout + result.stderr)
        for state in ("NAEEMDL_RUNTIME_READY", "NAEEMDL_WSLG_MISSING", "NAEEMDL_RUNTIME_MISSING"):
            if state in output:
                return state
        return "UNKNOWN"

    def refresh(self) -> None:
        self.has_wsl, self.has_ubuntu, self.ubuntu_uses_wsl2 = self.distro_status()
        self.runtime_check = self.runtime_status() if self.ubuntu_uses_wsl2 else "UNKNOWN"
        self.runtime_ready = self.runtime_check == "NAEEMDL_RUNTIME_READY"

        if not self.has_wsl:
            self.install_button.setText("Install WSL 2 + Ubuntu")
            self.install_button.setEnabled(True)
            self.install_detail.setText(
                "Install WSL 2 and Ubuntu. Windows may ask for administrator approval and a restart."
            )
        elif not self.has_ubuntu:
            self.install_button.setText("Install Ubuntu")
            self.install_button.setEnabled(True)
            self.install_detail.setText(
                "WSL is installed, but no Linux distribution is registered. If this button does not finish Ubuntu setup, "
                "run wsl --install --distribution Ubuntu in PowerShell, then open Ubuntu from the Start menu."
            )
        elif not self.ubuntu_uses_wsl2:
            self.install_button.setText("Upgrade Ubuntu to WSL 2")
            self.install_button.setEnabled(True)
            self.install_detail.setText("This Ubuntu distribution is using WSL 1. Upgrade it before continuing.")
        else:
            self.install_button.setText("WSL 2 and Ubuntu are ready")
            self.install_button.setEnabled(False)
            self.install_detail.setText("WSL 2 and the Ubuntu distribution are installed.")

        self.ubuntu_button.setEnabled(self.has_ubuntu)
        self.runtime_button.setEnabled(self.ubuntu_uses_wsl2)
        self.launch_button.setEnabled(self.runtime_ready)
        if self.runtime_ready:
            self.status.setText("Setup verified. Launch NaeemDL when you’re ready.")
        elif self.runtime_check == "NAEEMDL_WSLG_MISSING" and not self.wslg_supported:
            self.status.setText("WSLg requires Windows 10 build 19044 or later, or Windows 11. Update Windows before continuing.")
        elif self.runtime_check == "NAEEMDL_WSLG_MISSING":
            self.status.setText("WSL is installed, but its Linux desktop support is unavailable. Update WSL and restart it, then verify again.")
        elif self.ubuntu_uses_wsl2:
            self.status.setText("WSL 2 is ready. Finish Ubuntu’s first-run setup, then install the NaeemDL runtime.")
        elif self.has_wsl and not self.has_ubuntu:
            self.status.setText(
                "WSL is installed, but Ubuntu is not registered yet. Install Ubuntu, open it once to finish setup, "
                "then choose Verify setup."
            )
        elif self.has_wsl:
            self.status.setText("Upgrade Ubuntu to WSL 2 to continue.")
        else:
            self.status.setText("NaeemDL needs WSL 2 and Ubuntu before it can connect to Google Colab on Windows.")

    def install_wsl(self) -> None:
        if not self.has_wsl or not self.has_ubuntu:
            executable = shutil.which("wsl.exe") or "wsl.exe"
            parameters = "--install -d Ubuntu"
        else:
            executable = shutil.which("wsl.exe") or "wsl.exe"
            parameters = f"--set-version {self.distro_name} 2"
        shell_execute = ctypes.windll.shell32.ShellExecuteW
        shell_execute.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_int,
        ]
        shell_execute.restype = ctypes.c_void_p
        result = shell_execute(None, "runas", executable, parameters, None, 1)
        if not result or result <= 32:
            QMessageBox.warning(self, APP_NAME, "Windows did not start the WSL setup. Try again from an administrator account.")
            return
        self.status.setText("Follow the Windows prompts. Restart if requested, then open NaeemDL and choose Verify setup.")

    def open_ubuntu(self) -> None:
        self.open_wsl_terminal(["--distribution", self.distro_name])
        self.status.setText("Complete Ubuntu’s first-run username and password setup, then return here.")

    def wsl_project_path(self) -> str:
        result = run_wsl([
            "--distribution", self.distro_name, "--exec", "wslpath", "-u", "-a", str(self.repo_root),
        ])
        if result.returncode != 0:
            raise OSError(decode_wsl(result.stderr).strip() or "WSL could not find the project folder.")
        return decode_wsl(result.stdout).strip()

    def install_runtime(self) -> None:
        try:
            source = shlex.quote(self.wsl_project_path())
        except (OSError, subprocess.TimeoutExpired) as error:
            QMessageBox.warning(self, APP_NAME, str(error))
            return
        command = "\n".join([
            "set -euo pipefail",
            f"source_path={source}",
            'target_path="$HOME/NaeemDL"',
            'mkdir -p "$target_path"',
            "tar -C \"$source_path\" --exclude=.git --exclude=.venv --exclude=.venv-windows "
            "--exclude=desktop/dist --exclude=__pycache__ -cf - . | tar -C \"$target_path\" -xf -",
            'cd "$target_path"',
            "if sh desktop/setup-wsl.sh --install-only; then",
            '    printf "%s\\n" "Setup finished. Return to NaeemDL and choose Verify setup."',
            "else",
            '    printf "%s\\n" "Setup failed. Review the error above, then close this window."',
            "fi",
            'read -r -p "Press Enter to close this terminal... " _',
        ])
        try:
            self.open_wsl_terminal([
                "--distribution", self.distro_name, "--exec", "bash", "-lc", command,
            ])
        except OSError as error:
            QMessageBox.warning(self, APP_NAME, f"Could not start Ubuntu setup. {error}")
            return
        self.status.setText("Runtime setup is running in the Ubuntu terminal. Return here and choose Verify setup when it finishes.")

    @staticmethod
    def open_wsl_terminal(arguments: list[str]) -> None:
        creation_flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        subprocess.Popen(["wsl.exe", *arguments], creationflags=creation_flags)

    def launch_app(self) -> None:
        if not self.runtime_ready:
            self.refresh()
            if not self.runtime_ready:
                QMessageBox.information(self, APP_NAME, "Complete and verify the WSL setup before launching NaeemDL.")
                return
        self.open_wsl_terminal([
            "--distribution", self.distro_name, "--exec", "bash", "-lc",
            'cd "$HOME/NaeemDL" && sh desktop/run-wsl.sh',
        ])
        self.status.setText("NaeemDL is starting in its WSLg window.")


def main() -> int:
    application = QApplication(sys.argv)
    application.setApplicationName(APP_NAME)
    application.setWindowIcon(QIcon(str(LOGO)))
    application.setStyle("Fusion")
    application.setStyleSheet(WSL_STYLE)
    window = WindowsSetupWindow()
    window.show()
    return application.exec()
