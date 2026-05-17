"""
Check Out This Joke — burn-on-read two-person chat rooms.

Architecture:
- Each room is identified by a random ID embedded in the URL: /r/<room_id>
- A room can hold at most 2 simultaneous participants (sockets).
- Messages are stored briefly in SQLite ONLY while waiting for delivery.
- Once the recipient confirms the message was read, the row is deleted.
- No accounts, no names. Knowledge of the link = membership.

Run locally:
    pip install -r requirements.txt
    python app.py
"""

# IMPORTANT: monkey-patch must happen before any other imports.
import eventlet
eventlet.monkey_patch()

from flask import Flask, request, send_from_directory, jsonify, redirect
from flask_socketio import SocketIO, emit, join_room, leave_room
import sqlite3
import secrets
import string
import threading
import time
import os

APP_DIR = os.path.dirname(os.path.abspath(__file__))
# On Render's free tier, the app directory is read-only. Use /tmp for the DB.
# /tmp gets wiped on every restart, but for a room-link app that's fine.
DB_DIR = os.environ.get("DB_DIR", "/tmp" if os.path.exists("/tmp") and os.access("/tmp", os.W_OK) else APP_DIR)
DB_PATH = os.path.join(DB_DIR, "joke.db")
MAX_MSG_LEN = 5000
ROOM_TTL_SECONDS = 60 * 60 * 24 * 30
PENDING_TTL_SECONDS = 60 * 60 * 24 * 7

app = Flask(__name__, static_folder=None)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="eventlet")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS rooms (
            id TEXT PRIMARY KEY,
            created INTEGER NOT NULL,
            last_active INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pending (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id TEXT NOT NULL,
            sender_token TEXT NOT NULL,
            text TEXT NOT NULL,
            created INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pending_room ON pending(room_id);
    """)
    conn.commit()
    conn.close()


def cleanup_loop():
    while True:
        try:
            conn = get_db()
            now = int(time.time())
            conn.execute("DELETE FROM pending WHERE created < ?", (now - PENDING_TTL_SECONDS,))
            conn.execute("DELETE FROM rooms WHERE last_active < ?", (now - ROOM_TTL_SECONDS,))
            conn.commit()
            conn.close()
        except Exception:
            pass
        time.sleep(3600)


presence_lock = threading.Lock()
presence = {}


def participants(room_id):
    with presence_lock:
        return set(presence.get(room_id, set()))


def add_participant(room_id, sid):
    with presence_lock:
        presence.setdefault(room_id, set()).add(sid)


def remove_participant(room_id, sid):
    with presence_lock:
        if room_id in presence:
            presence[room_id].discard(sid)
            if not presence[room_id]:
                del presence[room_id]


def random_id(n=14):
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def touch_room(room_id):
    conn = get_db()
    conn.execute("UPDATE rooms SET last_active = ? WHERE id = ?", (int(time.time()), room_id))
    conn.commit()
    conn.close()


@app.route("/")
def index():
    return send_from_directory(APP_DIR, "index.html")


@app.route("/r/<room_id>")
def room_page(room_id):
    if not all(c in string.ascii_lowercase + string.digits for c in room_id):
        return redirect("/")
    return send_from_directory(APP_DIR, "index.html")


@app.route("/api/create_room", methods=["POST"])
def create_room():
    conn = get_db()
    for _ in range(10):
        rid = random_id()
        try:
            now = int(time.time())
            conn.execute(
                "INSERT INTO rooms (id, created, last_active) VALUES (?, ?, ?)",
                (rid, now, now),
            )
            conn.commit()
            conn.close()
            return jsonify({"room_id": rid})
        except sqlite3.IntegrityError:
            continue
    conn.close()
    return jsonify({"error": "could not create room"}), 500


socket_to_room = {}
socket_to_token = {}


@socketio.on("join")
def on_join(data):
    room_id = data.get("room_id", "")
    if not room_id or not all(c in string.ascii_lowercase + string.digits for c in room_id):
        emit("error", {"message": "Bad room ID"})
        return

    conn = get_db()
    row = conn.execute("SELECT id FROM rooms WHERE id = ?", (room_id,)).fetchone()
    conn.close()
    if not row:
        emit("error", {"message": "Room not found"})
        return

    sid = request.sid
    current = participants(room_id)
    if len(current) >= 2 and sid not in current:
        emit("error", {"message": "Room is full"})
        return

    token = secrets.token_hex(8)
    socket_to_room[sid] = room_id
    socket_to_token[sid] = token
    add_participant(room_id, sid)
    join_room(room_id)
    touch_room(room_id)

    emit("joined", {"token": token, "participant_count": len(participants(room_id))})
    emit("peer_status", {"present": True, "count": len(participants(room_id))}, to=room_id, include_self=False)

    conn = get_db()
    rows = conn.execute(
        "SELECT id, sender_token, text FROM pending WHERE room_id = ? AND sender_token != ? ORDER BY id",
        (room_id, token),
    ).fetchall()
    pending_msgs = [{"id": r["id"], "text": r["text"], "sender_token": r["sender_token"]} for r in rows]
    conn.close()
    for p in pending_msgs:
        emit("message", p)


@socketio.on("send")
def on_send(data):
    sid = request.sid
    room_id = socket_to_room.get(sid)
    token = socket_to_token.get(sid)
    if not room_id or not token:
        emit("error", {"message": "Not in a room"})
        return

    text = (data.get("text") or "").strip()
    if not text:
        return
    if len(text) > MAX_MSG_LEN:
        emit("error", {"message": "Message too long"})
        return

    others = participants(room_id) - {sid}
    touch_room(room_id)

    if others:
        transient_id = "live-" + secrets.token_hex(6)
        for other_sid in others:
            socketio.emit("message", {
                "id": transient_id,
                "text": text,
                "sender_token": token,
            }, to=other_sid)
        emit("sent", {"delivered": True})
    else:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pending (room_id, sender_token, text, created) VALUES (?, ?, ?, ?)",
            (room_id, token, text, int(time.time())),
        )
        conn.commit()
        conn.close()
        emit("sent", {"delivered": False})


@socketio.on("burn")
def on_burn(data):
    sid = request.sid
    room_id = socket_to_room.get(sid)
    if not room_id:
        return
    msg_id = data.get("id", "")
    if isinstance(msg_id, int) or (isinstance(msg_id, str) and msg_id.isdigit()):
        conn = get_db()
        conn.execute("DELETE FROM pending WHERE id = ? AND room_id = ?", (int(msg_id), room_id))
        conn.commit()
        conn.close()


@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    room_id = socket_to_room.pop(sid, None)
    socket_to_token.pop(sid, None)
    if room_id:
        remove_participant(room_id, sid)
        leave_room(room_id)
        socketio.emit("peer_status", {
            "present": len(participants(room_id)) > 0,
            "count": len(participants(room_id)),
        }, to=room_id)


# Initialize the database and start background cleanup whenever this module
# is imported (which is what gunicorn does in production). The __main__ block
# below only runs when launched directly with `python app.py`.
init_db()
threading.Thread(target=cleanup_loop, daemon=True).start()


if __name__ == "__main__":
    print("Check Out This Joke running at http://localhost:5000")
    socketio.run(app, host="0.0.0.0", port=5000, debug=False, allow_unsafe_werkzeug=True)
