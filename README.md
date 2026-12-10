<div align="center">

<img src="desktop/assets/naeemdl.png" alt="NaeemDL logo" width="220">

# NaeemDL

### A polished desktop control panel for downloads that run on Google Colab and save to Google Drive.

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Qt](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![License: MIT](https://img.shields.io/badge/License-MIT-7BC8F6.svg)](LICENSE)

**macOS · Linux · Windows with WSL 2**

</div>

NaeemDL is an open-source desktop app by **Naeem Asghar**. Paste a supported link, choose the options you need, and let a Google Colab runtime do the work. Downloaded files are written into your Google Drive. The desktop app displays the queue, status, transfer progress, speed, and history.

## Contents

- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Google Drive folders](#google-drive-folders)
- [Supported sources and actions](#supported-sources-and-actions)
- [Requirements](#requirements)
- [Install and run](#install-and-run)
- [Connect Google Drive](#connect-google-drive)
- [Download a file](#download-a-file)
- [YouTube quality and playlists](#youtube-quality-and-playlists)
- [GitHub repositories and releases](#github-repositories-and-releases)
- [Torrent policy and support](#torrent-policy-and-support)
- [History, pause, and file tools](#history-pause-and-file-tools)
- [Data and privacy](#data-and-privacy)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Contributing](#contributing)
- [License](#license)

## Highlights

- A native Qt desktop interface with a download queue, active jobs, completed history, progress bars, transfer speeds, and job status.
- Cloud-side transfer execution through Google's Colab CLI. Download payloads go from the Colab runtime to Google Drive instead of being saved as completed downloads on the computer running NaeemDL.
- Automatic creation of an organized folder structure in My Drive.
- Format and quality selection for supported videos, audio, and playlists before a transfer begins.
- Source-specific options for GitHub releases and archives.
- Pause, resume, retry, and remove-from-history controls.
- Windows first-run setup that guides users through WSL 2, Ubuntu, runtime installation, verification, and launch.
- The system browser is used for Google sign-in. Colab's browser or notebook UI is not embedded in the app.

## How it works

```mermaid
flowchart LR
    A["NaeemDL desktop app"] -->|"Colab CLI commands and job code"| B["Google Colab runtime"]
    B -->|"Downloads and writes files"| C["Mounted Google Drive"]
    B -->|"Progress and job status"| A
    A -->|"Opens for Google authorization"| D["System browser"]
```

The desktop app runs locally as a user interface and job controller. The Colab CLI starts or reconnects to a Colab runtime, mounts Drive, sends the job code, and streams job events back to the app. The app does not show a Colab notebook or a Chromium window.

The system browser is needed for interactive Google authorization. The download itself runs in Colab. On Windows, the app's setup screen runs natively, while the download app and Colab CLI run in Ubuntu on WSL 2 and display through WSLg.

## Google Drive folders

When NaeemDL connects Drive, it creates this layout under **My Drive**:

```text
NaeemDL/
├── Torrents/
├── Direct Links/
├── Youtube/
└── Github/
```

| Folder | Content |
| --- | --- |
| `Torrents` | Torrent job output |
| `Direct Links` | Direct HTTP, HTTPS, and FTP downloads |
| `Youtube` | YouTube videos, audio, playlists, and supported media URLs |
| `Github` | Repository archives, release files, GitHub metadata, and GitHub token configuration |

Files are saved and organized in Drive. The app's queue and history are stored in local application data. Removing a completed job from the app's history does not delete its Drive file.

## Supported sources and actions

| Source or action | What NaeemDL does | Drive destination |
| --- | --- | --- |
| HTTP and HTTPS | Downloads a file URL on Colab | `NaeemDL/Direct Links` |
| FTP | Downloads a file URL on Colab | `NaeemDL/Direct Links` |
| YouTube video or playlist | Reads available formats, then downloads the selected output on Colab | `NaeemDL/Youtube` |
| Supported audio source | Lists source audio and conversion choices such as MP3, M4A, Opus, WAV, and FLAC | `NaeemDL/Youtube` |
| GitHub repository URL | Downloads the repository source archive | `NaeemDL/Github` |
| GitHub release URL | Downloads the selected release's assets and/or source archives | `NaeemDL/Github` |
| Magnet or `.torrent` | Sends a torrent job to the aria2 worker in Colab | `NaeemDL/Torrents` |
| Completed Drive file | Creates a ZIP archive or calculates a SHA-256 checksum | Beside the selected Drive item |

NaeemDL can also accept supported HLS/DASH media URLs and `.torrent` descriptor URLs. The exact formats available depend on what the source exposes to the Colab runtime. Sites can change their behavior, and some links require access or authentication not provided by the app.

## Requirements

### All platforms

- A Google account that can use Google Colab and Google Drive.
- An internet connection.
- Access to a Google Drive with enough available storage.
- Python **3.12 or later** for the desktop app.
- A browser on the computer for Google's interactive sign-in.
- Colab availability and account quotas sufficient for your jobs.

### macOS and Linux

- Python 3.12 or later.
- Qt runtime libraries required by PySide6 on your Linux distribution.
- Google Colab CLI support for macOS and Linux. See the [official Colab CLI README](https://github.com/googlecolab/google-colab-cli#readme).

### Windows

- Windows 10 build 19044 or later, or Windows 11, with WSLg support.
- WSL 2, Ubuntu, virtualization enabled, and permission to install Windows components.
- Python 3.12 for the native setup screen. The launcher attempts a per-user installation through `winget` when Python is missing.

Google's Colab CLI does not currently support native Windows. NaeemDL uses Ubuntu on WSL 2 to run it on Windows. WSL and Ubuntu are installed during setup and are not bundled into the repository.

## Install and run

### macOS

1. Install Python 3.12 or later.
2. Get the project files. To use the ZIP without Git, open the repository on GitHub, select **Code → Download ZIP**, extract it, and open Terminal in the extracted folder. Or, if Git is installed, run:

   ```sh
   git clone https://github.com/sirnaeemasghar/naeem_downloader.git
   cd naeem_downloader
   ```

3. From the project folder, create a virtual environment, install the dependencies, and run NaeemDL:

   ```sh
   python3 -m venv .venv
   .venv/bin/python -m pip install -r desktop/requirements.txt
   sh desktop/run.sh
   ```

Optional: build a Finder launcher with `sh desktop/build-mac.sh`, then open `desktop/dist/NaeemDL.app`. The launcher uses the source checkout and its `.venv`, so keep it inside the checkout. This script builds a local launcher, not a standalone installer.

### Linux

Install Python 3.12 or later and the Qt libraries required by PySide6. On Ubuntu or Debian, the following packages cover the commonly needed Qt libraries:

```sh
sudo apt update
sudo apt install -y python3 python3-venv libxcb-cursor0 libxkbcommon-x11-0
```

Get the project files. To use the ZIP without Git, open the repository on GitHub, select **Code → Download ZIP**, extract it, and open a terminal in the extracted folder. Or, if Git is installed, run:

```sh
git clone https://github.com/sirnaeemasghar/naeem_downloader.git
cd naeem_downloader
```

From the project folder, create a virtual environment, install the dependencies, and launch the app:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r desktop/requirements.txt
sh desktop/run.sh
```

Your Linux desktop may also need a Secret Service keyring to store sign-in credentials securely.

### Windows

Git is optional. Get the project using either method:

1. **Download ZIP (no Git required):** Open the repository on GitHub, select **Code → Download ZIP**, then extract the ZIP file.
2. **Clone with Git:** In PowerShell, run:

   ```powershell
   git clone https://github.com/sirnaeemasghar/naeem_downloader.git
   cd naeem_downloader
   ```

Open the extracted or cloned project folder, then double-click `desktop/NaeemDL-Windows.cmd`.

The setup window guides you through the remaining steps:

- Install WSL 2 and Ubuntu. Windows may request administrator approval and a restart.
- Open Ubuntu once and create the Linux username and password it requests.
- Return to NaeemDL Setup and choose **Install or update runtime**. Ubuntu installs the Linux packages, Python environment, Qt, keyring support, and Colab CLI. Enter the Ubuntu password when `sudo` requests it.
- Choose **Verify setup**, then **Launch NaeemDL** after setup is verified.

The setup window copies the app source from the Windows project folder into `~/NaeemDL` in Ubuntu. The app and Colab CLI run there and WSLg displays the app on the Windows desktop. To launch it later, reopen `desktop/NaeemDL-Windows.cmd` and choose **Launch NaeemDL**.

#### If Ubuntu is not detected

If **Finish Ubuntu setup** and **Install or update runtime** remain disabled, WSL has not registered an Ubuntu distribution yet. Restart Windows if WSL setup requested it. If the setup window still reports no installed distribution, open **PowerShell as Administrator** and run:

```powershell
wsl.exe --list --online
wsl.exe --install --distribution Ubuntu
```

When installation finishes, open **Ubuntu** from the Start menu and complete its first-run username and password setup. Reopen NaeemDL Setup and choose **Verify setup**. The later setup buttons become available after Windows reports Ubuntu configured for WSL 2.

For more platform setup notes, see the [desktop guide](desktop/README.md).

## Connect Google Drive

1. Start NaeemDL.
2. Choose **Connect Google Drive**.
3. Follow the authorization instructions. NaeemDL opens the Google sign-in page in your **system browser** when needed.
4. Return to the app and complete any code or Drive-mount confirmation it requests.
5. Wait for the app to report **Drive connected**.

The first connection can create a Colab runtime and mount Drive. Keep the app open while a job is active. If Colab disconnects or its runtime expires, reconnect Drive before retrying a job.

## Download a file

1. Connect Google Drive.
2. Choose **New download**.
3. Paste one or more links, one per line. NaeemDL detects common source types automatically.
4. Optionally select a source type, set a filename for a single item, or choose a local `.torrent` descriptor.
5. Choose **Add to queue**. The app runs one active job at a time and displays progress in the downloads table.

The app offers pause/resume or retry controls where the current job state allows them. If a source rejects the request, requires an unconfigured login, or is no longer available, the app marks the job as failed and shows the error it received.

## YouTube quality and playlists

For a supported YouTube URL, NaeemDL first asks Colab to inspect the available formats. It then shows a selection window before starting the download.

Available choices may include:

- Video with audio, video only, or original audio.
- Available video resolutions, frame rates, file formats, and source format IDs.
- Audio conversion to MP3, M4A, Opus, WAV, or FLAC when the source and runtime provide the needed components.
- Downloading the first playlist item or the entire playlist.

For a playlist, NaeemDL inspects the first available item as a sample. A selected maximum resolution is applied as a cap for the playlist. Formats vary by source and may change over time. Colab installs media tools such as yt-dlp and FFmpeg in the runtime when they are needed.

## GitHub repositories and releases

Paste a repository homepage, a release page, or a release-tag URL. Auto-detection or the GitHub source mode supports:

- Repository source archives.
- The latest release, a specific tagged release, or all releases.
- Selecting release assets, source archives, README, and license files.

Public repository archives generally work without a token. If GitHub requires authorization or you want to access a private repository, create a GitHub token with read access to the repository and save it in Drive as:

```text
My Drive/NaeemDL/Github/.naeemdl/github_token.txt
```

The app can then use the **Use saved GitHub token from Drive** option. Keep this token private. Anyone who can read that Drive file can use the token. If GitHub returns HTTP 401, check that the token is valid, has access to that repository, and has not expired or been revoked. A token is not needed for public archives that GitHub serves anonymously.

## Torrent policy and support

The app includes an aria2 worker for magnet links and `.torrent` descriptors. The worker runs on the Colab runtime, writes its payload into the mounted Drive folder, and reports progress to the desktop app. A fresh Colab runtime installs aria2 when the first torrent job runs.

**Google's Colab FAQ explicitly prohibits downloading torrents and peer-to-peer file-sharing on managed Colab runtimes.** Google may stop a torrent job or restrict runtime access. Do not use the torrent feature on a managed Colab runtime. See Google's [Colab usage restrictions](https://research.google.com/colaboratory/faq.html#which-activities-are-restricted-in-colab).

The torrent worker accepts BitTorrent v1 magnet links, HTTP/HTTPS `.torrent` links, and local `.torrent` files under 16 MiB. Private torrent mode disables DHT and peer exchange. Torrent speed and availability depend on peers, trackers, network conditions, and the runtime. The app cannot guarantee that a torrent is available or completes.

## History, pause, and file tools

- **Downloads** shows the full queue and past jobs.
- **Active** filters jobs in progress or queued.
- **History** shows completed and failed jobs.
- **Remove from history** removes a finished entry from the app's local history only. It does not delete anything from Google Drive.
- **Pause** and **Resume** act on the selected job when available. Failed jobs can be retried after reconnecting Drive.
- **Open Drive** takes you to Google Drive. Double-clicking a completed row also opens its Drive location.
- **SHA-256** calculates a checksum for the selected Drive file. Once calculated, the checksum can be copied from the app.
- **Create ZIP** creates an archive beside the selected Drive item.

## Data and privacy

- Download payloads are processed in the Colab runtime and saved to the mounted Google Drive.
- The app stores queue/history and Colab CLI session configuration in its per-user application data. It does not keep downloaded media payloads as files on the local computer.
- Google authorization uses the Colab CLI and the system browser. Google and Colab handle account authorization and runtime access.
- A local `.torrent` descriptor is read and sent to Colab as job input. The torrent's downloaded payload is written in Drive.
- GitHub tokens are optional and, if used, are read from the Drive file described above. Protect that Drive file as you would any other credential.
- Jobs and cloud runtimes are subject to Google Colab, Google Drive, and source-site limits and policies.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| The app says the Colab CLI is missing | Re-run the dependency installation from the matching platform instructions. |
| Google sign-in does not finish | Complete the page in your system browser, return to NaeemDL, then follow its code or Drive-mount prompt. |
| Drive is disconnected | Choose **Connect Google Drive** again. The Colab runtime may have expired or lost its Drive mount. |
| YouTube formats cannot be read | Confirm the URL is publicly reachable, reconnect Drive, and try again later. Source formats and site rules can change. |
| GitHub shows HTTP 401 | Remove or replace the saved token, check its repository access, or try a public repository without a token. |
| Windows cannot install WSL | Check virtualization and Windows updates, approve the administrator prompt, restart if requested, then reopen setup. |
| Windows says WSLg is unavailable | Update WSL, confirm the Windows version supports WSLg, restart WSL, and select **Verify setup** again. |
| The Linux window does not appear on Windows | Ensure WSL 2 and WSLg are enabled, rerun setup, and verify that Ubuntu can open Linux GUI applications. |
| A torrent is blocked or interrupted | Colab prohibits torrenting on managed runtimes. The app cannot override that restriction. |

## Repository layout

```text
naeem_downloader/
├── README.md
├── LICENSE
└── desktop/
    ├── app.py                    # PySide6 desktop interface and queue
    ├── colab.py                  # Colab CLI session and job orchestration
    ├── downloads.py              # Direct, media, GitHub, ZIP, and checksum jobs
    ├── torrent_worker.py         # aria2 worker executed on Colab
    ├── windows_setup.py          # Native Windows WSL 2 setup window
    ├── assets/naeemdl.png        # App logo
    ├── requirements.txt          # macOS/Linux/WSL dependencies
    ├── requirements-windows.txt  # Native Windows setup-window dependency
    ├── NaeemDL-Windows.cmd       # Windows entry point
    ├── setup-wsl.sh              # WSL runtime installer
    ├── run-wsl.sh                # WSL app launcher
    ├── run.sh                    # macOS/Linux app launcher
    ├── build-mac.sh              # Optional local Finder launcher builder
    └── README.md                 # Platform guide
```

## Contributing

Issues and pull requests are welcome. Please include your operating system, Python version, source type, and the exact error text when reporting a problem. Do not post Google authorization codes, Colab session files, GitHub tokens, or private download links in an issue.

For local development, create the same virtual environment described in [Install and run](#install-and-run). The desktop entry point is `python -m desktop`.

## License

NaeemDL is available under the [MIT License](LICENSE).
