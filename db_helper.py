import os
import json
import base64
import sqlite3
import hashlib
import threading
import urllib.request
import urllib.error
from datetime import datetime
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "strongflwl.db")

_DB_LOCK = threading.Lock()
_SYNC_TIMER = None
_INITIAL_PULLED = False
_LAST_SYNC_STATUS = "초기화 대기 중"


def _get_github_config():
    token = ""
    repo = ""
    db_path = "strongflwl.db"
    branch = ""
    try:
        if "GITHUB_TOKEN" in st.secrets:
            token = str(st.secrets["GITHUB_TOKEN"]).strip()
        if "GITHUB_REPO" in st.secrets:
            repo = str(st.secrets["GITHUB_REPO"]).strip()
        if "GITHUB_DB_PATH" in st.secrets and str(st.secrets["GITHUB_DB_PATH"]).strip():
            db_path = str(st.secrets["GITHUB_DB_PATH"]).strip().lstrip("/")
        if "GITHUB_BRANCH" in st.secrets and str(st.secrets["GITHUB_BRANCH"]).strip():
            branch = str(st.secrets["GITHUB_BRANCH"]).strip()
    except Exception:
        pass

    token = token or os.environ.get("GITHUB_TOKEN", "").strip()
    repo = repo or os.environ.get("GITHUB_REPO", "").strip()
    db_path = os.environ.get("GITHUB_DB_PATH", db_path).strip().lstrip("/") or "strongflwl.db"
    branch = os.environ.get("GITHUB_BRANCH", branch).strip()
    return token, repo, db_path, branch


def get_github_sync_status():
    token, repo, db_path, _ = _get_github_config()
    if not token or not repo:
        return False, "Secrets 미설정 (GITHUB_TOKEN / GITHUB_REPO 확인)"
    if token in ("ghp_...", "발급받은_ghp_토큰"):
        return False, "GITHUB_TOKEN에 실제 토큰 값을 입력해야 합니다"
    return True, f"{repo}/{db_path} ({_LAST_SYNC_STATUS})"


def _github_api_request(url: str, token: str, method: str = "GET", payload: dict = None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "strongflwl-streamlit-db-sync",
    }
    data_bytes = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data_bytes = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def pull_db_from_github_once():
    global _INITIAL_PULLED, _LAST_SYNC_STATUS
    if _INITIAL_PULLED:
        return
    _INITIAL_PULLED = True

    token, repo, gh_path, branch = _get_github_config()
    if not token or not repo or token in ("ghp_...", "발급받은_ghp_토큰"):
        _LAST_SYNC_STATUS = "토큰 미설정"
        return

    api_url = f"https://api.github.com/repos/{repo}/contents/{gh_path}"
    if branch:
        api_url += f"?ref={branch}"
    try:
        info = _github_api_request(api_url, token, method="GET")
        content_b64 = info.get("content", "")
        if content_b64:
            db_bytes = base64.b64decode(content_b64.replace("\n", ""))
            if db_bytes.startswith(b"SQLite format 3"):
                with _DB_LOCK:
                    with open(DB_PATH, "wb") as f:
                        f.write(db_bytes)
                _LAST_SYNC_STATUS = "GitHub DB 불러오기 완료"
    except urllib.error.HTTPError as e:
        if e.code == 404:
            _LAST_SYNC_STATUS = "새 DB 생성 대기 중 (404)"
        else:
            _LAST_SYNC_STATUS = f"불러오기 오류 HTTP {e.code}"
    except Exception as e:
        _LAST_SYNC_STATUS = f"불러오기 오류: {e}"


def push_db_to_github_now(commit_msg: str = "chore: sync strongflwl.db from streamlit"):
    global _LAST_SYNC_STATUS
    token, repo, gh_path, branch = _get_github_config()
    if not token or not repo or token in ("ghp_...", "발급받은_ghp_토큰") or not os.path.exists(DB_PATH):
        return False

    base_api_url = f"https://api.github.com/repos/{repo}/contents/{gh_path}"
    get_url = f"{base_api_url}?ref={branch}" if branch else base_api_url

    for attempt in range(2):
        try:
            with _DB_LOCK:
                with open(DB_PATH, "rb") as f:
                    db_bytes = f.read()

            if not db_bytes.startswith(b"SQLite format 3"):
                return False

            sha = None
            try:
                existing = _github_api_request(get_url, token, method="GET")
                sha = existing.get("sha")
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise

            payload = {
                "message": commit_msg,
                "content": base64.b64encode(db_bytes).decode("ascii"),
            }
            if sha:
                payload["sha"] = sha
            if branch:
                payload["branch"] = branch

            _github_api_request(base_api_url, token, method="PUT", payload=payload)
            _LAST_SYNC_STATUS = f"동기화 완료 ({datetime.now().strftime('%H:%M:%S')})"
            return True
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt == 0:
                continue
            _LAST_SYNC_STATUS = f"저장 오류 HTTP {e.code}"
            print(f"[GitHub DB Push Error] HTTP {e.code}: {e.reason}")
            return False
        except Exception as e:
            _LAST_SYNC_STATUS = f"저장 오류: {e}"
            print(f"[GitHub DB Push Error] {e}")
            return False
    return False


def schedule_github_db_sync(commit_msg: str = "chore: update strongflwl.db", immediate: bool = False):
    global _SYNC_TIMER
    token, repo, _, _ = _get_github_config()
    if not token or not repo or token in ("ghp_...", "발급받은_ghp_토큰"):
        return

    if immediate:
        if _SYNC_TIMER is not None:
            _SYNC_TIMER.cancel()
        push_db_to_github_now(commit_msg)
        return

    if _SYNC_TIMER is not None:
        _SYNC_TIMER.cancel()
    _SYNC_TIMER = threading.Timer(1.2, push_db_to_github_now, args=(commit_msg,))
    _SYNC_TIMER.daemon = True
    _SYNC_TIMER.start()


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    pull_db_from_github_once()
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id_num INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                userid TEXT UNIQUE NOT NULL,
                passwd TEXT NOT NULL,
                status_msg TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        cur.execute("PRAGMA table_info(users)")
        cols = [r["name"] for r in cur.fetchall()]
        if "status_msg" not in cols:
            cur.execute("ALTER TABLE users ADD COLUMN status_msg TEXT NOT NULL DEFAULT ''")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_planners (
                userid TEXT PRIMARY KEY,
                planner_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (userid) REFERENCES users(userid)
            )
        """)
        conn.commit()
        conn.close()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def register_user(username: str, userid: str, password: str):
    if not username.strip() or not userid.strip() or not password.strip():
        return False, "모든 항목을 입력해 주세요."
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute("SELECT id_num FROM users WHERE userid = ?", (userid.strip(),))
            if cur.fetchone():
                return False, "이미 사용 중인 아이디입니다."
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cur.execute(
                "INSERT INTO users (username, userid, passwd, status_msg, created_at) VALUES (?, ?, ?, ?, ?)",
                (username.strip(), userid.strip(), hash_password(password), "", now_str),
            )
            conn.commit()
        except Exception as e:
            return False, f"회원가입 오류: {e}"
        finally:
            conn.close()

    schedule_github_db_sync(f"chore: register user {userid.strip()}", immediate=True)
    return True, "회원가입이 완료되었습니다. 로그인 탭에서 로그인해 주세요."


def authenticate_user(userid: str, password: str):
    if not userid.strip() or not password.strip():
        return None
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT id_num, username, userid, passwd, status_msg FROM users WHERE userid = ?",
            (userid.strip(),),
        )
        row = cur.fetchone()
        conn.close()
    if not row:
        return None
    if row["passwd"] == hash_password(password) or row["passwd"] == password:
        return {
            "id_num": row["id_num"],
            "username": row["username"],
            "userid": row["userid"],
            "status_msg": row["status_msg"] or "",
        }
    return None


def get_user_by_userid(userid: str):
    if not userid or userid == "guest":
        return None
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT id_num, username, userid, status_msg FROM users WHERE userid = ?",
            (userid.strip(),),
        )
        row = cur.fetchone()
        conn.close()
    if not row:
        return None
    return {
        "id_num": row["id_num"],
        "username": row["username"],
        "userid": row["userid"],
        "status_msg": row["status_msg"] or "",
    }


def update_user_status_msg(userid: str, new_msg: str):
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("UPDATE users SET status_msg = ? WHERE userid = ?", (new_msg.strip(), userid))
        conn.commit()
        conn.close()
    schedule_github_db_sync(f"chore: update status for {userid}", immediate=True)
    return True


def load_user_planner_json(userid: str):
    if not userid or userid == "guest":
        return None
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT planner_json FROM user_planners WHERE userid = ?", (userid,))
        row = cur.fetchone()
        conn.close()
    return row["planner_json"] if row else None


def save_user_planner_json(userid: str, planner_json: str):
    if not userid or userid == "guest":
        return False
    with _DB_LOCK:
        conn = get_connection()
        cur = conn.cursor()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            """
            INSERT INTO user_planners (userid, planner_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(userid) DO UPDATE SET
                planner_json = excluded.planner_json,
                updated_at = excluded.updated_at
            """,
            (userid, planner_json, now_str),
        )
        conn.commit()
        conn.close()
    schedule_github_db_sync(f"chore: update planner for {userid}", immediate=False)
    return True
