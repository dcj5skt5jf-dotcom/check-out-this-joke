# Check Out This Joke

A private two-person chat where each message is hidden behind a drag-to-reveal mask. The recipient drags their finger or cursor across the bars to read the text. Hovered characters are permanently destroyed.

## Quick start (local)

```bash
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000 in your browser.

## Import this into GitHub

**Option A — Import existing repository (recommended):**
1. Download this folder as a zip
2. On GitHub, click **+** → **Import repository** is for migrating from another git host, so instead use this path:
3. On GitHub, click **+** → **New repository**, name it `check-out-this-joke`, leave it empty (no README, no .gitignore, no license — they're already in this folder)
4. On your computer:
   ```bash
   cd check-out-this-joke
   git init
   git add .
   git commit -m "Initial commit"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/check-out-this-joke.git
   git push -u origin main
   ```

**Option B — Upload via web UI:**
1. Create empty repo on GitHub
2. Click **uploading an existing file** on the empty repo page
3. Drag the entire contents of this folder in
4. Commit

## Deploy to Render.com (free)

This repo includes a `render.yaml`, so Render configures itself:

1. Sign in to https://render.com
2. Click **New +** → **Blueprint**
3. Connect your GitHub account if you haven't
4. Select your `check-out-this-joke` repo
5. Render reads `render.yaml`, sets up the build/start commands, and gives you a URL like `https://check-out-this-joke.onrender.com`

Free tier sleeps after 15 minutes of inactivity (first request after that takes ~30s to spin back up). Fine for personal use.

### Alternative: manual setup on Render
If you don't want to use the blueprint:
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `gunicorn --worker-class eventlet -w 1 app:app`

## Deploy to other hosts

The `Procfile` is included, so this also works as-is on:
- **Railway.app** — connect GitHub repo, auto-detects Procfile
- **Fly.io** — `fly launch` from inside the repo
- **Heroku** — `git push heroku main` (paid only as of 2022)
- **Any VPS with gunicorn** — `gunicorn --worker-class eventlet -w 1 -b 0.0.0.0:8000 app:app` then put nginx in front for HTTPS

**Important:** WebSockets require HTTPS in production for iOS Safari. Render, Railway, and Fly all give you HTTPS automatically.

## How it works

1. **Person A** opens the site, clicks "Create Room" → server gives them a URL like `/r/abc123...`
2. They share that URL once with **Person B** (iMessage, AirDrop, email, etc.)
3. Both open the link → both connect via WebSocket to the same room
4. They type messages back and forth. Each message shows up as an orange bar mask in the other person's chat.
5. Recipient drags to reveal — each spot stays visible for ~1.5s, then the characters there are permanently deleted from the DOM.
6. Once ~85% of a message has been burned, the server is told to drop any stored copy.

## File layout

```
check-out-this-joke/
├── app.py            Flask + Socket.IO backend
├── index.html        Single-page frontend
├── requirements.txt  Python dependencies
├── runtime.txt       Pins Python 3.11
├── Procfile          Start command for Heroku-style hosts
├── render.yaml       One-click Render Blueprint config
├── .gitignore        Excludes db, venv, etc.
└── README.md         This file
```

The SQLite database (`joke.db`) is created at runtime and excluded from git.

## Limits & tuning

- **Two people max per room.** Third joiner gets "Room is full."
- **Rooms with no activity for 30 days get auto-pruned** (`ROOM_TTL_SECONDS` in `app.py`).
- **Undelivered messages expire after 7 days** (`PENDING_TTL_SECONDS`).
- **Reveal linger:** 1500ms — change `REVEAL_LINGER_MS` in `index.html` to adjust how long each spot stays visible.

## Security caveats (honest)

- Messages pass through the server in plaintext (no end-to-end encryption)
- Briefly stored in SQLite when the recipient is offline
- Until the recipient drags to read, DevTools or the network tab on their machine can inspect the message
- Browser history may contain the room URL
- Knowledge of the link = membership; share the link carefully

For real privacy you'd add end-to-end encryption with the key in the URL fragment so the server never sees plaintext.
