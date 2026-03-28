# m327web

A small Flask app for:
- uploading files
- turning text into speech
- generating text videos in multiple formats
- asking ChatGPT questions and saving answer screenshots

## Features

- Upload images and text files
- Read text files aloud with `espeak-ng`
- Generate videos in landscape and portrait formats from 240p to 4K
- Ask ChatGPT a question and save the answer as a screenshot-style PNG
- Optionally generate audio and video from a ChatGPT answer
- Browse generated outputs in the web UI

## Requirements

- Python 3.10+
- `ffmpeg`
- `ffprobe`
- `espeak-ng`
- OpenAI API key for ChatGPT screenshot features

## Install

### 1) Clone the repo

```bash
git clone https://github.com/YOUR_USERNAME/m327web.git
cd m327web
```

### 2) Install system packages

Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y ffmpeg espeak-ng python3 python3-venv
```

### 3) Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4) Set your OpenAI API key

```bash
export OPENAI_API_KEY=your_key_here
```

## Run

```bash
source .venv/bin/activate
python app.py
```

Then open:

```text
http://127.0.0.1:8000/
```

## Project structure

```text
m327web/
├── app.py
├── requirements.txt
├── static/
│   └── style.css
├── templates/
│   └── index.html
├── uploads/        # runtime only, gitignored
└── generated/      # runtime only, gitignored
```

## Notes

- `uploads/` and `generated/` are created automatically at runtime.
- ChatGPT features use the OpenAI Responses API.
- If `OPENAI_API_KEY` is missing, upload and local media features still work, but ChatGPT screenshot generation will fail.

## Minimal GitHub version

The intended GitHub version only needs these tracked files:
- `app.py`
- `requirements.txt`
- `README.md`
- `static/style.css`
- `templates/index.html`
- `.gitignore`
