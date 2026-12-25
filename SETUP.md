# CloudSmell

![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![Node.js 24](https://img.shields.io/badge/node.js-24-green)

CloudSmell scans code for problems that can cause trouble or waste money in the cloud, explains each problem in your web browser, and can optionally suggest AI-generated fixes. It runs on your own computer.

## Contents

- [Overview](#overview)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Step-by-step setup](#step-by-step-setup)
- [Your first scan](#your-first-scan)
- [Scanning your own code](#scanning-your-own-code)
- [Day-to-day use](#day-to-day-use)
- [Optional AI fixes and pull requests](#optional-ai-fixes-and-pull-requests)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Security notes](#security-notes)
- [Documentation](#documentation)
- [License](#license)

## Overview

The checker is called **CloudSmell**. Each problem it reports is a **finding**, shown with its file, line and an explanation. Your first scan uses an example that comes with the app, so you don’t need a GitHub account, a cloud account or an AI key to try it.

**Features**

- Scan from four sources: built-in **Samples**, **Upload** (local files), **Paste** (a snippet) or **GitHub** (a public repository URL).
- Findings are split into **errors** and **warnings**, counted separately. Select one to see its file, line and explanation.
- GitHub scans also include a separate **workflow check**.
- **History** lets you reopen a saved scan.
- Optional AI fixes for Cloud Smell findings, GitHub Actions findings, or both.
- For GitHub scans, optionally propose the fixes as a **pull request**. For local inputs, download the fixed files.

**How it works in plain words:** the app runs on your own computer and you use it through your normal web browser. The address starts with `127.0.0.1`, which always means “this computer”.

## Requirements

| Requirement | Version | Used for |
|---|---|---|
| Windows or Mac | | Running the app |
| [Python](https://www.python.org/downloads/) | 3.12 | Running the app |
| [Node.js](https://nodejs.org/en/download) (includes npm) | 24 | Building the web interface |
| Internet connection | | Downloading dependencies during setup |
| AI provider key (Gemini in the supplied setup) | Optional | AI fixes |
| GitHub access with push permission | Optional | Pull requests |

## Quick start

For people comfortable with a terminal. Run these in the application folder (the one containing `pyproject.toml` and `web`). New to this? Skip to [Step-by-step setup](#step-by-step-setup).

**Windows (Command Prompt)**

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[api,bench,llm]"
cd web
npm ci
npm run build
cd ..
.venv\Scripts\python.exe -m api.app
```

**Mac (Terminal)**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[api,bench,llm]"
cd web
npm ci
npm run build
cd ..
.venv/bin/python -m api.app
```

Then open http://127.0.0.1:8787/scan.

## Step-by-step setup

**Three habits that prevent most problems**

- Run **one command at a time**. Paste it, press Enter, and wait until you can type again before the next one.
- Copy commands exactly. Do not retype them.
- If a step shows an error, stop and check [Troubleshooting](#troubleshooting) before moving on.

### Step 1: Find the right folder

1. If you downloaded a ZIP file from GitHub, extract it first. On Windows, right-click it and choose **Extract All**. On Mac, double-click it.
2. Open the extracted repository folder (e.g. `CloudSmell`).
3. Check that you can see **both** a file named `pyproject.toml` and a folder named `web` inside it.

This is called **the application folder** below.

### Step 2: Install Python and Node.js

1. **Python 3.12** from [Python downloads](https://www.python.org/downloads/). On Windows, if the installer shows the options **Python launcher** and **Add Python to PATH**, tick both. They let your computer find Python later.
2. **Node.js 24** (it includes npm) from [Node.js downloads](https://nodejs.org/en/download).

When both installers have finished, **close any command windows that are open**. Otherwise they won’t notice the new programs.

### Step 3: Open a command window in the application folder

A **command window** is a plain text screen where you type instructions instead of clicking. You only need to copy, paste and press Enter. The important part is opening it **inside the application folder**.

**On Windows**

1. In File Explorer, open the application folder (the one containing `pyproject.toml`).
2. Click once in the **address bar** at the top of the window.
3. Type `cmd` and press **Enter**. A black window called **Command Prompt** opens.

To paste into Command Prompt, right-click inside the window or press Ctrl+V.

**On Mac**

1. Open **Terminal** (press Command+Space, type Terminal, press Return).
2. Type `cd` followed by **one space**. Don’t press Return yet.
3. In Finder, drag the application folder into the Terminal window.
4. Press **Return**.

### Step 4: Check the tools are installed

**Windows**

```bat
py -3.12 --version
node --version
npm --version
```

**Mac**

```sh
python3.12 --version
node --version
npm --version
```

You should see **Python 3.12.something**, then **v24.something**, then a version number for npm. If a command says it isn’t recognized or can’t be found, see [Troubleshooting](#troubleshooting).

### Step 5: One-time setup

This downloads files, so it is the slowest part. You only do it once. Run the lines **one at a time** and wait for each to finish.

**Windows**

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[api,bench,llm]"
cd web
npm ci
npm run build
cd ..
```

**Mac**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[api,bench,llm]"
cd web
npm ci
npm run build
cd ..
```

| Line | In plain words |
|---|---|
| First line (`... -m venv .venv`) | Creates a private space for the app’s Python pieces, so it doesn’t mix with anything else on your computer. |
| Second line (`... pip install ...`) | Downloads and installs the app’s Python parts, including the optional `api`, `bench` and `llm` groups. |
| `cd web` | Moves into the folder named `web`. |
| `npm ci` | Downloads the pieces the web interface needs. |
| `npm run build` | Builds the web page you will use in your browser. |
| `cd ..` | Moves back out to the main application folder. |

A line has finished when you can type again at the bottom of the window. Lots of scrolling text while it works is normal. If you see the word **ERROR**, stop and check [Troubleshooting](#troubleshooting).

### Step 6: Start the app

**Windows**

```bat
.venv\Scripts\python.exe -m api.app
```

**Mac**

```sh
.venv/bin/python -m api.app
```

The window will show a message saying the server is running. You won’t get a new typing line afterwards, and **that is expected**: the app is busy running. **Leave this window open the whole time you use CloudSmell.** Closing it stops the app.

## Your first scan

1. Once the window says the server is running, open [CloudSmell on this computer](http://127.0.0.1:8787/scan) in your web browser.
2. Choose **Samples**, then click **Scan good_app**. At the top of the results, CloudSmell should say it found **no cloud smells** in the **three files** it checked.
3. Click **New scan**, then **Scan bad_app**. This sample is built to have problems. CloudSmell should show **seven findings**: **five errors** and **two warnings**.
4. Click any finding to see its file, line and explanation.

If you saw those results, the app is working.

## Scanning your own code

Click **New scan** and choose a source:

- **Upload**: choose files from your computer.
- **Paste**: paste a short piece of code.
- **GitHub**: enter the web address of a *public* GitHub repository. GitHub scans also show a separate check of its workflow files.

Click **History** to reopen a scan you ran earlier.

## Day-to-day use

**Start again later.** You do **not** repeat Step 5. Open a command window in the application folder (Step 3), run the start command from Step 6, then open http://127.0.0.1:8787/scan.

**Stop the app.** Click the server window and press **Ctrl+C** (hold Control and press C). Then close the window.

## Optional AI fixes and pull requests

Scanning works without any of this.

### Add your AI key

1. Open the application folder in a plain text editor (Notepad on Windows, TextEdit in plain text mode on Mac).
2. Create or open a file named exactly `.env` beside `pyproject.toml`. Start the name with a dot and make sure it doesn’t end in `.txt`. On Windows, choose **Save as type: All files** when saving. On Mac, files starting with a dot are hidden in Finder; press Command+Shift+. to show them.
3. Add or update this line with your own key:

```dotenv
gemini_key=replace_with_your_own_key
```

4. Save the file and keep it private.
5. Restart the app so it reads the change: press **Ctrl+C** in the server window, then run the start command from Step 6 again.

### Use AI fixes

1. In your scan results, find **Next: fix** and click a fix button.
2. Choose **Cloud Smell only**, **GitHub Actions only** or **Both**, depending on which options appear for your findings.
3. Review the proposed changes. **Back to Next: Fix** returns you to your scan.

For scans of your own files, use the **download** option to get the fixed files.

### Propose changes on GitHub (pull request)

A **pull request** is a proposal for changes that someone can review before accepting them. It doesn’t change the project by itself.

For a GitHub scan with changes, click **Proceed for PR**, then:

1. Choose which fixes to include when asked.
2. Use a repository or fork **where you have permission to push changes**.
3. Check your access, review the listed files, and only then confirm.

## Configuration

| Setting | Where | Purpose | Required |
|---|---|---|---|
| `gemini_key` | `.env` file beside `pyproject.toml` | Your AI provider key, used for AI fixes | Optional |

Restart the app after changing `.env`. The app is served at `http://127.0.0.1:8787`.

## Troubleshooting

| What you see | What it means and what to do |
|---|---|
| Python, node or npm “is not recognized” (Windows) or “command not found” (Mac) | The program isn’t installed yet, or the window was opened before the install finished. Finish the installer, close the window, open a new one (Step 3) and repeat Step 4. |
| The command can’t find `pyproject.toml` or `package.json` | You are probably in the wrong folder. Python commands run in the main application folder (the one with `pyproject.toml`). The two npm commands run inside the `web` folder. If you ran `cd web`, remember to run `cd ..` afterwards. |
| The browser says it can’t connect | The app must still be running. Check the server window is open and shows the “running” message, and use the address printed there. If port 8787 is already in use, CloudSmell may already be running on it, so try opening the address anyway. |
| You closed the server window by accident | The app stopped. Open a new command window in the application folder (Step 3) and run the start command (Step 6). |
| CloudSmell reports no supported files or limited coverage | Try the built-in sample first. Then read the list of skipped files and the reasons on the results page. If a repository scan hit its limit, try a smaller folder. |
| An AI fix shows “HTTP 429” | Your AI provider says you have used up your allowance. Check your quota on the provider’s site. For a daily limit, wait for it to reset or use a project that still has quota. After changing the key, restart the app and try the fix again. |

## Project layout

```text
CloudSmell/
├── pyproject.toml                   # Python project definition and dependencies
├── api/                             # Backend, started with: python -m api.app
├── web/                             # Web interface, built with npm
├── Demo_Video.mp4                   # Demo walkthrough video
├── CloudSmell-Walkthrough.pptx      # Presentation deck
├── Documentation.md                 # Plain-language overview
├── clouds.py                        # Standalone demo script
├── .venv/                           # Private Python environment (created in Step 5)
└── .env                             # Your private settings (you create this; optional)
```

## Security notes

- Treat your `.env` file like a password. Never share or email it, and never commit it to a repository.
- Only create pull requests in repositories or forks where you have permission to push, and review the listed files before confirming.
