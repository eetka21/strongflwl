import os
import sqlite3
import hashlib
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "strongflwl.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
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
        return True, "회원가입이 완료되었습니다. 로그인 탭에서 로그인해 주세요."
    except Exception as e:
        return False, f"회원가입 오류: {e}"
    finally:
        conn.close()


def authenticate_user(userid: str, password: str):
    if not userid.strip() or not password.strip():
        return None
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


def update_user_status_msg(userid: str, new_msg: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET status_msg = ? WHERE userid = ?", (new_msg.strip(), userid))
    conn.commit()
    conn.close()
    return True


def load_user_planner_json(userid: str):
    if not userid or userid == "guest":
        return None
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT planner_json FROM user_planners WHERE userid = ?", (userid,))
    row = cur.fetchone()
    conn.close()
    return row["planner_json"] if row else None


def save_user_planner_json(userid: str, planner_json: str):
    if not userid or userid == "guest":
        return False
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
    return True


def get_user_by_userid(userid: str):
    if not userid or userid == "guest":
        return None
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
