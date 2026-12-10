# NaeemDL desktop setup

This directory contains the cross-platform desktop client, its Colab job workers, the NaeemDL logo, and platform launchers.

For full feature, security, and usage documentation, see the [project README](../README.md).

## macOS and Linux

Use Python 3.12 or later. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r desktop/requirements.txt
sh desktop/run.sh
```

Ubuntu or Debian users may need Qt's X11 libraries:

```sh
sudo apt update
sudo apt install -y python3 python3-venv libxcb-cursor0 libxkbcommon-x11-0
```

macOS users can optionally create a Finder launcher with `sh desktop/build-mac.sh`. It uses the source checkout and its `.venv`, so keep the generated app in `desktop/dist` and leave it inside the checkout.

## Windows

Double-click `NaeemDL-Windows.cmd`. The native setup window guides WSL 2 and Ubuntu installation, Ubuntu first-run setup, runtime installation, verification, and launch. The application and Colab CLI run in Ubuntu on WSL 2 and display through WSLg.

Windows requires Python 3.12 for the native setup window. The launcher attempts to install it for the current user with `winget` if needed. WSL installation can require administrator approval and a restart.

## Components

- `app.py`: Qt interface, queue, progress display, history, and file tools.
- `colab.py`: Google Colab CLI sessions, Drive mounting, and progress events.
- `downloads.py`: direct transfers, media format selection, GitHub jobs, ZIP, and SHA-256.
- `torrent_worker.py`: aria2 job worker sent to Colab. Google's Colab policy prohibits torrent downloads on managed runtimes.
- `windows_setup.py`: native Windows setup window for WSL 2 and Ubuntu.
