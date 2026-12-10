"""Desktop window and background job coordinator."""

from __future__ import annotations

import os
import shutil
import sys
from functools import partial
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import (
    QEvent, QLockFile, QProcess, QSize, QStandardPaths, Qt, QUrl,
)
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .colab import ColabSession
from .downloads import (
    APP_NAME, GITHUB_MODES, Job, media_selection, name_from_url, read_jobs, safe_name, save_jobs, source_kind, web_url,
)


LOGO = Path(__file__).with_name("assets") / "naeemdl.png"
DRIVE_BREADCRUMB = f"Google Drive  /  My Drive  /  {APP_NAME}"
ACTIVE = {"Queued", "Checking formats", "Choose format", "Downloading", "Pausing"}
RETRYABLE = {"Paused", "Failed"}
UNITS = ("B", "KB", "MB", "GB", "TB")
STYLESHEET = """
QWidget {
    background: #141922; color: #e4eaf3; font-size: 13px;
}
QWidget#sidebar { background: #10151e; border-right: 1px solid #293243; }
QWidget#mainPanel { background: #141922; }
QLabel { background: transparent; }
QLabel#pageTitle { font-size: 31px; font-weight: 700; color: #f5f8fd; }
QLabel#emptyTitle { font-size: 20px; font-weight: 650; color: #e4eaf3; }
QLabel#muted, QLabel#folder, QLabel#progress, QLabel#section { color: #9daac0; }
QLabel#section { font-size: 11px; font-weight: 650; }
QLabel#count { font-size: 26px; font-weight: 650; color: #eff5ff; }
QFrame#metric, QFrame#emptyPanel {
    background: #1b2330; border: 1px solid #29364a; border-radius: 12px;
}
QFrame#emptyPanel QLabel { border: none; }
QPushButton {
    padding: 8px 13px; color: #e3ebf9; border: 1px solid #36465e;
    background: #253145; border-radius: 7px; font-weight: 600;
}
QPushButton:hover { background: #31415b; }
QPushButton:pressed { background: #1d293c; }
QPushButton:disabled { color: #8291a9; background: #1e2837; border-color: #2c3748; }
QPushButton#primary {
    background: #82acff; border-color: #82acff; color: #101a2c;
}
QPushButton#primary:hover { background: #a3c3ff; border-color: #a3c3ff; }
QPushButton#nav {
    text-align: left; font-weight: 550; border: 1px solid transparent;
    background: transparent; color: #aebbd1; padding: 10px 12px;
}
QPushButton#nav:hover { background: #1b2536; color: #edf3ff; }
QPushButton#nav:checked { background: #233452; color: #d9e7ff; border-color: #324a72; }
QTableWidget {
    background: #1a2230; alternate-background-color: #1d2737;
    border: 1px solid #2c394d; border-radius: 9px;
    selection-background-color: #334d78; selection-color: #fff;
    outline: none;
}
QHeaderView { background: #1a2230; }
QHeaderView::section {
    background: #212c3d; color: #adbbd3; border: 0; padding: 11px 9px; font-weight: 650;
}
QTableWidget::item { padding: 7px 9px; }
QProgressBar { background: #2b394f; border: none; border-radius: 2px; }
QProgressBar::chunk { background: #85acff; border-radius: 2px; }
QLineEdit, QPlainTextEdit, QComboBox {
    background: #1b2330; border: 1px solid #3a4b64; border-radius: 7px;
    color: #e4eaf3; padding: 8px; selection-background-color: #4668aa;
}
QLineEdit:focus, QPlainTextEdit:focus { border-color: #82acff; }
QToolTip { background: #27354a; color: #e4eaf3; border: 1px solid #495e7d; }
"""


def byte_size(size: float) -> str:
    for unit in UNITS[:-1]:
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def error_message(error: Exception) -> str:
    return str(error) or type(error).__name__


def label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    return widget


def open_browser(url: str) -> None:
    if os.environ.get("WSL_DISTRO_NAME"):
        opener = shutil.which("wslview")
        if opener and QProcess.startDetached(opener, [url])[0]:
            return
    QDesktopServices.openUrl(QUrl(url))


class AddDialog(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("New download")
        self.setMinimumWidth(490)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(label("Download URLs", "section"))
        self.links = QPlainTextEdit()
        self.links.setPlaceholderText("Paste links or magnets, one per line")
        self.links.setFixedHeight(116)
        layout.addWidget(self.links)
        layout.addWidget(QPushButton("Choose .torrent file…", clicked=self.choose_torrent_file))
        layout.addWidget(label("Source type", "section"))
        self.kind = QComboBox()
        for title, kind in [
            ("Auto-detect", "Auto"), ("Direct file", "Direct"), ("Torrent or magnet", "Torrent"),
            ("Video or playlist", "Video"), ("Audio (MP3)", "Audio"),
            ("GitHub source archive", "GitHub"),
            ("GitHub latest release", "GitHubLatest"),
            ("GitHub specific release tag", "GitHubRelease"),
            ("GitHub all releases", "GitHubAll"),
        ]:
            self.kind.addItem(title, kind)
        layout.addWidget(self.kind)
        self.github_options = QWidget()
        github_layout = QHBoxLayout(self.github_options)
        github_layout.setContentsMargins(0, 0, 0, 0)
        self.github_controls = {}
        for key, title in [
            ("assets", "Assets"), ("source", "Source archives"), ("readme", "README"), ("license", "License"),
        ]:
            check = QCheckBox(title)
            check.setChecked(key in {"assets", "source"})
            github_layout.addWidget(check)
            self.github_controls[key] = check
        self.github_auth = QCheckBox("Use saved GitHub token from Drive")
        layout.addWidget(self.github_options)
        layout.addWidget(self.github_auth)
        self.github_options.hide()
        self.github_auth.hide()
        self.private_torrent = QCheckBox("Private torrent · disable DHT and peer exchange")
        self.private_torrent.hide()
        layout.addWidget(self.private_torrent)
        self.kind.currentIndexChanged.connect(self.show_source_options)
        layout.addWidget(label("Filename (single download only)", "section"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Use the filename provided by the server")
        layout.addWidget(self.name)
        destination = label(DRIVE_BREADCRUMB, "muted")
        destination.setWordWrap(True)
        layout.addWidget(destination)
        self.error = label("", "muted")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add to queue")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.urls: list[str] = []
        self.links.setFocus()

    def choose_torrent_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a torrent descriptor", filter="BitTorrent (*.torrent)")
        if path:
            self.links.appendPlainText(Path(path).as_uri())
            if self.kind.currentData() not in {"Auto", "Torrent"}:
                self.kind.setCurrentIndex(self.kind.findData("Auto"))

    def show_source_options(self) -> None:
        kind = self.kind.currentData()
        self.github_options.setVisible(kind in GITHUB_MODES)
        self.github_auth.setVisible(kind in GITHUB_MODES)
        self.private_torrent.setVisible(kind == "Torrent")
        for key in ("assets", "source"):
            self.github_controls[key].setVisible(kind != "GitHub")

    def github_selection(self) -> dict | None:
        if self.kind.currentData() not in GITHUB_MODES:
            return None
        choices = {key: check.isChecked() for key, check in self.github_controls.items()}
        choices["auth"] = self.github_auth.isChecked()
        return choices

    def validate(self) -> None:
        try:
            self.urls = list(dict.fromkeys(
                web_url(line) for line in self.links.toPlainText().splitlines() if line.strip()
            ))
            if not self.urls:
                raise ValueError("Paste a link or choose a .torrent file.")
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        self.accept()


class ConsentDialog(QDialog):
    def __init__(self, parent: QWidget, kind: str, url: str):
        super().__init__(parent)
        self.setWindowTitle("Connect Google Drive")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        instructions = (
            "Sign in on Google’s authorization page, then paste the code Google displays."
            if kind == "code" else
            "Approve the Google Drive mount in your browser, then click Continue."
        )
        copy = label(instructions, "muted")
        copy.setWordWrap(True)
        layout.addWidget(copy)
        if url:
            layout.addWidget(QPushButton(
                "Open Google authorization page",
                clicked=lambda: open_browser(url),
            ))
            layout.addWidget(QPushButton(
                "Copy authorization link",
                clicked=lambda: QApplication.clipboard().setText(url),
            ))
        self.code = QLineEdit()
        self.code.setEchoMode(QLineEdit.EchoMode.Password)
        self.code.setPlaceholderText("Google authorization code")
        if kind == "code":
            layout.addWidget(self.code)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        confirm.setText("Continue")
        confirm.setObjectName("primary")
        if kind == "code":
            confirm.setEnabled(False)
            self.code.textChanged.connect(lambda text: confirm.setEnabled(bool(text.strip())))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class MediaFormatDialog(QDialog):
    def __init__(self, parent: QWidget, job: Job, info: dict):
        super().__init__(parent)
        self.info = info
        self.setWindowTitle("Choose download format")
        self.setMinimumWidth(565)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        title = label(info["title"], "emptyTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        self.playlist = QCheckBox("Download entire playlist")
        if info["playlist"]:
            detail = label(f"Formats are based on {info['sample']}. The selected video resolution is the maximum for the playlist.", "muted")
            detail.setWordWrap(True)
            layout.addWidget(detail)
            self.playlist.setChecked(True)
            layout.addWidget(self.playlist)

        self.output = QComboBox()
        self.formats = QComboBox()
        self.formats.setPlaceholderText("Select an available quality")
        layout.addWidget(label("Output", "section"))
        layout.addWidget(self.output)
        layout.addWidget(label("Quality or source format", "section"))
        layout.addWidget(self.formats)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        self.confirm = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm.setText("Download to Drive")
        self.confirm.setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        rows = info["formats"]
        if any(row["video"] for row in rows):
            self.output.addItem("Video with audio", "video")
        if any(row["video"] and not row["audio"] for row in rows):
            self.output.addItem("Video only", "silent")
        if any(row["audio"] and not row["video"] for row in rows):
            self.output.addItem("Original audio", "audio")
        if any(row["audio"] for row in rows):
            for codec in ("MP3", "M4A", "Opus", "WAV", "FLAC"):
                self.output.addItem(f"Convert audio to {codec}", codec.lower())
        if job.kind == "Audio" and self.output.findData("mp3") != -1:
            self.output.setCurrentIndex(self.output.findData("mp3"))
        self.output.currentIndexChanged.connect(self.populate_formats)
        self.formats.currentIndexChanged.connect(lambda index: self.confirm.setEnabled(index >= 0))
        self.populate_formats()

    def populate_formats(self) -> None:
        self.formats.clear()
        output = self.output.currentData()
        self.formats.addItem("Best available", None)
        for row in sorted(
            self.info["formats"], key=lambda item: (item["height"] or 0, item["abr"] or 0), reverse=True
        ):
            if output == "video":
                use = row["video"]
            elif output == "silent":
                use = row["video"] and not row["audio"]
            elif output == "audio":
                use = row["audio"] and not row["video"]
            else:
                use = row["audio"]
            if not use:
                continue
            details = [row["ext"].upper()]
            if row["height"]:
                details.insert(0, f"{row['height']}p")
            if row["fps"]:
                details.append(f"{row['fps']:g} fps")
            if row["abr"] and output not in {"video", "silent"}:
                details.append(f"{row['abr']:g} kbps")
            if row["size"]:
                details.append(byte_size(row["size"]))
            if output == "video" and not row["audio"]:
                details.append("adds audio")
            if row["note"]:
                details.append(row["note"])
            details.append(f"ID {row['id']}")
            self.formats.addItem(" · ".join(details), row)
        self.formats.setCurrentIndex(-1)
        self.confirm.setEnabled(False)

    def selected_format(self) -> dict:
        selection = media_selection(
            self.formats.currentData(), self.output.currentData(), self.info["playlist"],
            first_only=self.info["playlist"] and not self.playlist.isChecked(), title=self.info["title"],
        )
        selection["label"] = f"{self.output.currentText()} · {self.formats.currentText()}"
        return selection


class Window(QMainWindow):
    def __init__(self, storage: Path, colab_executable: Path | None = None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(LOGO)))
        self.resize(1120, 730)
        self.setMinimumSize(900, 570)
        self.state_file = storage / "colab-downloads.json"
        self.colab = ColabSession(storage, self, colab_executable)
        self.colab.connection.connect(self.connection_changed)
        self.colab.phase.connect(self.notify)
        self.colab.consent.connect(self.request_consent)
        self.colab.job_progress.connect(self.transfer_progress)
        self.colab.job_done.connect(self.transfer_finished)
        self.colab.pause_failed.connect(self.pause_failed)
        self.active: Job | None = None
        self.speed = 0.0
        self.consent_dialog: ConsentDialog | None = None
        self.format_dialog: MediaFormatDialog | None = None
        self.jobs: list[Job] = []
        self.rows: dict[str, int] = {}
        self.filter = "Downloads"
        self.build()
        try:
            self.jobs = read_jobs(self.state_file)
        except (OSError, ValueError, TypeError) as error:
            self.notify(f"Download history could not be read. {error_message(error)}")
            self.state_file = storage / "recovered-colab-downloads.json"
            try:
                self.jobs = read_jobs(self.state_file)
            except (OSError, ValueError, TypeError):
                self.state_file = storage / "new-colab-downloads.json"
        self.refresh()

    def build(self) -> None:
        shell = QWidget()
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(shell)
        sidebar = QWidget(objectName="sidebar")
        sidebar.setFixedWidth(210)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 25, 18, 20)
        side.setSpacing(8)
        logo = QLabel()
        logo.setAccessibleName(APP_NAME)
        logo.setPixmap(self.windowIcon().pixmap(QSize(150, 150), self.devicePixelRatioF()))
        side.addWidget(logo, alignment=Qt.AlignmentFlag.AlignHCenter)
        side.addWidget(label("By Naeem Asghar", "section"), alignment=Qt.AlignmentFlag.AlignHCenter)
        side.addSpacing(14)
        self.navigation = {}
        for title in ("Downloads", "Active", "History"):
            button = QPushButton(title, objectName="nav", checkable=True)
            button.clicked.connect(partial(self.set_filter, title))
            self.navigation[title] = button
            side.addWidget(button)
        self.navigation["Downloads"].setChecked(True)
        side.addStretch()
        self.drive_status = label("Drive disconnected", "muted")
        side.addWidget(self.drive_status)
        side.addWidget(QPushButton("Open Google Drive", objectName="nav", clicked=self.open_drive))
        layout.addWidget(sidebar)

        panel = QWidget(objectName="mainPanel")
        main = QVBoxLayout(panel)
        main.setContentsMargins(29, 25, 29, 19)
        main.setSpacing(18)
        header = QHBoxLayout()
        self.page_title = label("Downloads", "pageTitle")
        header.addWidget(self.page_title)
        header.addStretch()
        self.connect_button = QPushButton("Connect Google Drive", objectName="primary", clicked=self.connect_drive)
        header.addWidget(self.connect_button)
        self.add_button = QPushButton("New download", objectName="primary", clicked=self.add_dialog)
        header.addWidget(self.add_button)
        main.addLayout(header)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self.counts = {}
        for name in ("In progress", "Queued", "Completed"):
            frame = QFrame(objectName="metric")
            box = QVBoxLayout(frame)
            box.setContentsMargins(15, 10, 15, 10)
            box.setSpacing(4)
            box.addWidget(label(name, "section"))
            value = label("0", "count")
            box.addWidget(value)
            self.counts[name] = value
            metrics.addWidget(frame, 1)
        main.addLayout(metrics)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["File", "Source", "Progress", "Status"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(55)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 138)
        self.table.setColumnWidth(2, 160)
        self.table.setColumnWidth(3, 112)
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_completed())
        self.stack.addWidget(self.table)

        empty = QFrame(objectName="emptyPanel")
        deck = QVBoxLayout(empty)
        deck.setSpacing(11)
        deck.addStretch()
        self.empty_title = label("", "emptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        deck.addWidget(self.empty_title)
        self.empty_copy = label("", "muted")
        self.empty_copy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        deck.addWidget(self.empty_copy)
        self.empty_action = QPushButton("Connect Google Drive", objectName="primary", clicked=self.empty_clicked)
        deck.addWidget(self.empty_action, alignment=Qt.AlignmentFlag.AlignCenter)
        deck.addStretch()
        self.stack.addWidget(empty)
        main.addWidget(self.stack, 1)

        controls = QHBoxLayout()
        self.pause_button = QPushButton("Pause", clicked=self.pause_selected)
        self.resume_button = QPushButton("Resume", clicked=self.resume_selected)
        self.reveal_button = QPushButton("Open Drive", clicked=self.open_completed)
        self.checksum_button = QPushButton("SHA-256", clicked=self.checksum_selected)
        self.zip_button = QPushButton("Create ZIP", clicked=partial(self.enqueue_file_tool, "Zip"))
        for button in (self.pause_button, self.resume_button, self.reveal_button, self.checksum_button, self.zip_button):
            controls.addWidget(button)
        controls.addStretch()
        self.remove_button = QPushButton("Remove from history", clicked=self.remove_history)
        self.remove_button.setToolTip("Keeps the file in Google Drive.")
        controls.addWidget(self.remove_button)
        main.addLayout(controls)

        self.status = label("", "muted")
        self.status.setWordWrap(True)
        self.folder_label = label(DRIVE_BREADCRUMB, "folder")
        self.folder_label.setWordWrap(True)
        main.addWidget(self.status)
        main.addWidget(self.folder_label)
        self.notify("Connect Google Drive to start downloading on Colab.")
        layout.addWidget(panel, 1)

        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction("New Download", QKeySequence.StandardKey.New, self.add_dialog)
        file_menu.addAction("Connect Google Drive", self.connect_drive)
        file_menu.addAction("Close Window", QKeySequence.StandardKey.Close, self.close)
        file_menu.addAction(f"Quit {APP_NAME}", QKeySequence.StandardKey.Quit, self.quit)

    def notify(self, message: str) -> None:
        self.status.setText(message)

    def set_filter(self, title: str, checked: bool = True) -> None:
        self.filter = title
        for name, button in self.navigation.items():
            button.setChecked(name == title)
        self.refresh()

    def connect_drive(self) -> None:
        if self.colab.state == "Connecting…":
            self.colab.cancel_connect()
        else:
            self.colab.connect_drive()

    def connection_changed(self, state: str) -> None:
        self.refresh()
        if state == "Drive connected":
            self.dispatch()

    def request_consent(self, kind: str, url: str) -> None:
        dialog = ConsentDialog(self, kind, url)
        self.consent_dialog = dialog
        dialog.finished.connect(partial(self.finish_consent, dialog))
        dialog.open()
        if kind == "code" and url:
            open_browser(url)

    def finish_consent(self, dialog: ConsentDialog, result: int) -> None:
        if result == QDialog.DialogCode.Accepted:
            self.colab.reply(dialog.code.text())
        else:
            self.colab.cancel_connect()
        dialog.code.clear()
        dialog.deleteLater()
        self.consent_dialog = None

    def empty_clicked(self) -> None:
        if self.colab.state == "Drive connected":
            self.add_dialog()
        else:
            self.connect_drive()

    def open_drive(self) -> None:
        open_browser("https://drive.google.com/drive/u/0/my-drive")

    def open_completed(self) -> None:
        job = self.selected()
        if job and job.state == "Completed":
            open_browser("https://drive.google.com/drive/u/0/search?q=" + quote(job.name, safe=""))

    def persist(self) -> None:
        try:
            save_jobs(self.state_file, self.jobs)
        except OSError as error:
            self.notify(f"Could not save download history. {error_message(error)}")

    def selected(self) -> Job | None:
        item = self.table.item(self.table.currentRow(), 0)
        return self.find_job(item.data(Qt.ItemDataRole.UserRole)) if item and item.isSelected() else None

    def find_job(self, job_id: str) -> Job | None:
        return next((job for job in self.jobs if job.id == job_id), None)

    def visible_jobs(self) -> list[Job]:
        if self.filter == "Active":
            return [job for job in self.jobs if job.state in ACTIVE]
        if self.filter == "History":
            return [job for job in self.jobs if job.state in {"Completed", "Failed"}]
        return self.jobs

    def refresh(self) -> None:
        selected = self.selected()
        self.page_title.setText(self.filter)
        jobs = self.visible_jobs()
        self.rows.clear()
        self.table.setRowCount(0)
        self.table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            self.rows[job.id] = row
            file_item = QTableWidgetItem(job.name)
            file_item.setData(Qt.ItemDataRole.UserRole, job.id)
            self.table.setItem(row, 0, file_item)
            self.table.setItem(row, 1, QTableWidgetItem(job.source))
            cell = QWidget()
            cell.setStyleSheet("background: transparent")
            progress_layout = QVBoxLayout(cell)
            progress_layout.setContentsMargins(9, 8, 12, 7)
            progress_layout.setSpacing(5)
            progress_text = label("", "progress")
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(4)
            progress_layout.addWidget(progress_text)
            progress_layout.addWidget(bar)
            self.table.setCellWidget(row, 2, cell)
            self.table.setItem(row, 3, QTableWidgetItem())
            self.render_row(job)

        if selected and selected.id in self.rows:
            self.table.selectRow(self.rows[selected.id])
        elif jobs:
            self.table.selectRow(0)
        self.stack.setCurrentIndex(0 if jobs else 1)
        empty_text = {
            "Downloads": ("No downloads yet", "Connect Drive, then paste a link to download it on Colab."),
            "Active": ("Nothing in progress", "Transfers in progress and queued downloads appear here."),
            "History": ("No completed downloads", "Finished files appear here when they’re ready."),
        }
        empty_title, empty_copy = empty_text[self.filter]
        connected = self.colab.state == "Drive connected"
        connecting = self.colab.state == "Connecting…"
        if connected and self.filter == "Downloads":
            empty_copy = "Paste a link or choose a .torrent file to send it to Google Drive."
        self.empty_title.setText(empty_title)
        self.empty_copy.setText(empty_copy)
        self.empty_action.setVisible(self.filter == "Downloads")
        self.empty_action.setText("Add a download" if connected else "Connect Google Drive")
        self.empty_action.setEnabled(not connecting)
        self.drive_status.setText("Colab · " + self.colab.state)
        self.connect_button.setText(
            "Cancel connection" if connecting else "Drive connected" if connected else "Connect Google Drive"
        )
        self.connect_button.setEnabled(not connected)
        self.add_button.setEnabled(connected)
        self.counts["In progress"].setText("1" if self.active else "0")
        self.counts["Queued"].setText(str(sum(job.state == "Queued" for job in self.jobs)))
        self.counts["Completed"].setText(str(sum(job.state == "Completed" for job in self.jobs)))
        self.update_actions()

    def render_row(self, job: Job) -> None:
        row = self.rows.get(job.id)
        if row is None:
            return
        cell = self.table.cellWidget(row, 2)
        progress_label = cell.findChild(QLabel)
        bar = cell.findChild(QProgressBar)
        detail = byte_size(job.received) if job.received or job.total else "—"
        speed = self.speed if job is self.active else 0
        if speed > 0:
            detail += f"  ·  {byte_size(speed)}/s"
        progress_label.setText(detail)
        if job.total:
            bar.setRange(0, 100)
            bar.setValue(min(100, int(job.received / job.total * 100)))
        elif job.state in {"Downloading", "Checking formats"}:
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 100)
            bar.setValue(100 if job.state == "Completed" else 0)
        status_item = self.table.item(row, 3)
        status_item.setText(job.state)
        status_item.setToolTip(job.error or job.checksum or (job.media or {}).get("label", ""))
        name_item = self.table.item(row, 0)
        name_item.setText(job.name)
        name_item.setToolTip(job.path or job.name)

    def update_actions(self) -> None:
        job = self.selected()
        self.pause_button.setEnabled(bool(job and job.state in {"Queued", "Downloading", "Checking formats"}))
        self.resume_button.setEnabled(bool(job and job.state in RETRYABLE and self.colab.state == "Drive connected"))
        self.resume_button.setText("Retry" if job and job.state == "Failed" else "Resume")
        self.remove_button.setEnabled(bool(job and job.state not in ACTIVE))
        self.reveal_button.setEnabled(bool(job and job.state == "Completed"))
        completed = bool(job and job.state == "Completed")
        tool_ready = completed and self.colab.state == "Drive connected"
        self.zip_button.setEnabled(tool_ready)
        self.checksum_button.setEnabled(tool_ready or bool(completed and job.checksum))
        self.checksum_button.setText("Copy SHA-256" if completed and job.checksum else "SHA-256")

    def remove_history(self) -> None:
        selected = self.selected()
        if not selected or selected.state in ACTIVE:
            return
        remaining = [job for job in self.jobs if job.id != selected.id]
        try:
            save_jobs(self.state_file, remaining)
        except OSError as error:
            self.notify(f"Could not remove the history entry. {error_message(error)}")
            return
        self.jobs = remaining
        self.notify(f"Removed {selected.name} from this app’s history.")
        self.refresh()

    def checksum_selected(self) -> None:
        job = self.selected()
        if job and job.checksum:
            QApplication.clipboard().setText(job.checksum)
            self.notify(f"Copied SHA-256 for {job.name}.")
        else:
            self.enqueue_file_tool("Checksum")

    def enqueue_file_tool(self, kind: str) -> None:
        source = self.selected()
        if not source or source.state != "Completed" or self.colab.state != "Drive connected":
            return
        name = f"{source.name}.zip" if kind == "Zip" else f"SHA-256 · {source.name}"
        job = Job(url=source.url, name=name, folder="", kind=kind, input_path=source.path)
        self.jobs.insert(0, job)
        self.dispatch()
        if job.id in self.rows:
            self.table.selectRow(self.rows[job.id])

    def add_dialog(self) -> None:
        if self.colab.state != "Drive connected":
            self.notify("Connect Google Drive before adding a download.")
            return
        dialog = AddDialog(self)
        if dialog.exec():
            name = dialog.name.text().strip() if len(dialog.urls) == 1 else ""
            self.enqueue(
                dialog.urls, name, dialog.kind.currentData(), dialog.github_selection(),
                torrent_private=dialog.private_torrent.isChecked(),
            )

    def enqueue(
        self, urls: list[str], filename: str = "", kind: str = "Auto", github: dict | None = None,
        torrent_private: bool = False,
    ) -> None:
        for url in urls:
            name = safe_name(filename) if filename else name_from_url(url)
            if not filename and source_kind(url, kind) == "Torrent" and name.lower().endswith(".torrent"):
                name = Path(name).stem
            job = Job(url=url, name=name, folder="", kind=kind, github=github, torrent_private=torrent_private)
            self.jobs.insert(0, job)
        self.set_filter("Downloads")
        self.dispatch()

    def dispatch(self) -> None:
        if not self.active and not self.format_dialog and self.colab.state == "Drive connected":
            job = next((job for job in reversed(self.jobs) if job.state == "Queued"), None)
            if job:
                kind = source_kind(job.url, job.kind)
                inspect = kind in {"Video", "Audio"} and not job.media
                self.active = job
                job.state = "Checking formats" if inspect else "Downloading"
                job.error = ""
                try:
                    self.colab.submit(job, inspect_formats=inspect)
                except (OSError, ValueError) as error:
                    job.state = "Failed"
                    job.error = error_message(error)
                    self.active = None
                    self.notify(job.error)
        self.persist()
        self.refresh()

    def transfer_progress(self, received: int, total: int | None, speed: float) -> None:
        if self.active:
            self.active.received, self.active.total = received, total
            self.speed = speed
            self.render_row(self.active)

    def transfer_finished(self, result: dict) -> None:
        job = self.active
        if not job:
            return
        self.active = None
        self.speed = 0
        event = result["event"]
        if event == "formats":
            job.state = "Choose format"
            self.notify("Select the quality and output format for this download.")
            dialog = MediaFormatDialog(self, job, result)
            self.format_dialog = dialog
            dialog.finished.connect(partial(self.finish_format_selection, dialog, job))
            self.persist()
            self.refresh()
            dialog.open()
            return
        if event == "completed":
            job.name, job.path = result["name"], result["path"]
            job.received = job.total = result["size"]
            job.state = "Completed"
            job.checksum = result.get("checksum", "")
            self.notify(f"SHA-256 for {job.name}   {job.checksum}" if job.checksum else f"Saved {job.name} to Google Drive.")
        elif event == "paused":
            job.state = "Paused"
            self.notify("Paused. Resume to continue the download.")
        else:
            job.state = "Paused" if event == "disconnected" else "Failed"
            job.error = result.get("message", "The backend could not finish this download.")
            self.notify(job.error)
        self.dispatch()

    def finish_format_selection(self, dialog: MediaFormatDialog, job: Job, result: int) -> None:
        if result == QDialog.DialogCode.Accepted and dialog.formats.currentIndex() >= 0:
            job.media = dialog.selected_format()
            job.state = "Queued"
        else:
            job.state = "Paused"
            self.notify("Format selection canceled. Resume to choose a format.")
        dialog.deleteLater()
        self.format_dialog = None
        self.dispatch()

    def pause_failed(self, message: str) -> None:
        if self.active:
            self.active.state = "Downloading"
            self.notify(message)
            self.refresh()

    def pause_selected(self) -> None:
        job = self.selected()
        if job and job is self.active and job.state in {"Downloading", "Checking formats"}:
            job.state = "Pausing"
            self.colab.pause()
        elif job and job.state == "Queued":
            job.state = "Paused"
        self.persist()
        self.refresh()

    def resume_selected(self) -> None:
        job = self.selected()
        if job and job.state in RETRYABLE and self.colab.state == "Drive connected":
            job.state = "Queued"
        self.dispatch()

    def closeEvent(self, event) -> None:
        if sys.platform == "darwin":
            event.ignore()
            self.hide()
        elif self.active or self.colab.state == "Connecting…":
            event.ignore()
            self.showMinimized()
        else:
            super().closeEvent(event)

    def quit(self) -> None:
        if self.active:
            self.notify(f"Pause the current download before quitting {APP_NAME}.")
            self.show()
            return
        if self.colab.state == "Connecting…":
            self.colab.cancel_connect()
        QApplication.quit()


class DesktopApplication(QApplication):
    window: Window | None = None

    def event(self, event) -> bool:
        if self.window and event.type() == QEvent.Type.ApplicationActivate:
            self.window.show()
            self.window.raise_()
        return super().event(event)


def main() -> int:
    if sys.platform == "win32":
        from .windows_setup import main as windows_setup_main

        return windows_setup_main()

    app = DesktopApplication(sys.argv)
    app.setOrganizationName(APP_NAME)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(LOGO)))
    app.setQuitOnLastWindowClosed(sys.platform != "darwin")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    storage = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    try:
        storage.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        QMessageBox.critical(None, APP_NAME, error_message(error))
        return 1
    lock = QLockFile(str(storage / "desktop.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} is already running.")
        return 1
    app.window = Window(storage)
    app.window.show()
    try:
        return app.exec()
    finally:
        lock.unlock()
