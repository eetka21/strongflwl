import os
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import date, datetime
import streamlit as st
import streamlit.components.v1 as components
import db_helper as _dbh
from db_helper import (
    init_db,
    register_user,
    authenticate_user,
    update_user_status_msg,
    load_user_planner_json,
    save_user_planner_json,
)

if hasattr(_dbh, "get_user_by_userid"):
    get_user_by_userid = _dbh.get_user_by_userid
else:
    def get_user_by_userid(userid: str):
        if not userid or userid == "guest":
            return None
        conn = _dbh.get_connection()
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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

st.set_page_config(
    page_title="학습 및 시험 일정 플래너",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_db()

DB_SYNC_PORT = 0

def _handle_cloud_planner_sync():
    raw_payload = st.session_state.get("cloud_db_sync_box", "")
    if not raw_payload:
        return
    try:
        payload = json.loads(raw_payload)
        userid = str(payload.get("userid", "")).strip()
        planner_obj = payload.get("planner")
        if userid and userid != "guest" and isinstance(planner_obj, dict):
            if "subjects" in planner_obj and "calendarByDate" in planner_obj:
                save_user_planner_json(userid, json.dumps(planner_obj, ensure_ascii=False))
    except Exception:
        pass
    finally:
        st.session_state["cloud_db_sync_box"] = ""



# 세션 상태 초기화 및 URL 쿼리 파라미터 기반 자동 로그인 복구
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "user_info" not in st.session_state:
    st.session_state.user_info = None

if not st.session_state.logged_in and "uid" in st.query_params:
    restored_user = get_user_by_userid(str(st.query_params["uid"]))
    if restored_user:
        st.session_state.logged_in = True
        st.session_state.user_info = restored_user
if "show_add_bar" not in st.session_state:
    st.session_state.show_add_bar = True
if "pending_action" not in st.session_state:
    st.session_state.pending_action = None
if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = 0
if "show_import_box" not in st.session_state:
    st.session_state.show_import_box = False
if "exam_input_ver" not in st.session_state:
    st.session_state.exam_input_ver = 0

is_auth = bool(st.session_state.logged_in and st.session_state.user_info)
current_userid = st.session_state.user_info["userid"] if is_auth else "guest"
current_username = st.session_state.user_info["username"] if is_auth else ""
current_status_msg = st.session_state.user_info.get("status_msg", "") if is_auth else ""

# 로그인한 계정의 DB 데이터 로드 (접속 환경이 아니라 회원가입한 계정 DB에서 직접 읽음)
db_planner_raw = load_user_planner_json(current_userid) if is_auth else None
db_planner_obj = None
if db_planner_raw:
    try:
        db_planner_obj = json.loads(db_planner_raw)
    except Exception:
        db_planner_obj = None


def ensure_base_planner_dict(planner_obj):
    if not planner_obj or not isinstance(planner_obj, dict):
        planner_obj = {
            "settings": {
                "viewSpan": "4w",
                "anchorDate": date.today().isoformat(),
                "assignMode": "copy",
                "includeSubjectName": True,
                "leftWidthPercent": 64,
                "showAddBar": True,
            },
            "subjects": [],
            "calendarByDate": {},
        }
    if "subjects" not in planner_obj or not isinstance(planner_obj["subjects"], list):
        planner_obj["subjects"] = []
    if "calendarByDate" not in planner_obj or not isinstance(planner_obj["calendarByDate"], dict):
        planner_obj["calendarByDate"] = {}
    return planner_obj


def append_exam_to_user_db(
    userid: str,
    ymd_str: str,
    category: str,
    text: str,
    subject_id: str = "",
    subject_name: str = "",
    subject_color: str = "none",
):
    if not userid or userid == "guest":
        return None
    raw = load_user_planner_json(userid)
    obj = None
    if raw:
        try:
            obj = json.loads(raw)
        except Exception:
            obj = None
    obj = ensure_base_planner_dict(obj)
    cal = obj["calendarByDate"]
    if ymd_str not in cal or not isinstance(cal[ymd_str], list):
        cal[ymd_str] = []
    day_list = cal[ymd_str]
    insert_idx = 0
    while insert_idx < len(day_list) and day_list[insert_idx].get("kind") == "exam":
        insert_idx += 1
    new_item = {
        "id": f"ci_{int(datetime.now().timestamp() * 1000)}_{len(day_list)}",
        "kind": "exam",
        "category": category or "일반",
        "text": text,
        "subjectId": subject_id or "",
        "subjectColor": subject_color or "none",
        "subjectName": subject_name or "",
        "sourceTaskId": None,
        "done": False,
    }
    day_list.insert(insert_idx, new_item)
    save_user_planner_json(userid, json.dumps(obj, ensure_ascii=False))
    return obj


def remove_exam_from_user_db(userid: str, ymd_str: str, item_id: str):
    if not userid or userid == "guest":
        return None
    raw = load_user_planner_json(userid)
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except Exception:
        return None
    obj = ensure_base_planner_dict(obj)
    cal = obj["calendarByDate"]
    if ymd_str in cal and isinstance(cal[ymd_str], list):
        cal[ymd_str] = [it for it in cal[ymd_str] if it.get("id") != item_id]
        if len(cal[ymd_str]) == 0:
            del cal[ymd_str]
    save_user_planner_json(userid, json.dumps(obj, ensure_ascii=False))
    return obj


def extract_exams_from_planner(planner_obj):
    if not planner_obj or not isinstance(planner_obj, dict):
        return []
    exams = []
    for ymd, items in planner_obj.get("calendarByDate", {}).items():
        for it in items:
            if it.get("kind") == "exam":
                exams.append({
                    "id": it.get("id", f"ex_{ymd}"),
                    "date": ymd,
                    "category": it.get("category", "기말고사"),
                    "text": it.get("text", ""),
                })
    return exams


# ==================== 몽글몽글 감성 힐링 디자인 (Warm Milk Cream & Soft Cloud Aesthetic) ====================
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Gowun+Dodum&display=swap');

    html, body, p, label, h1, h2, h3, h4, input, textarea, select, button {
        font-family: 'Gowun Dodum', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif !important;
    }

    [data-testid="stIconMaterial"],
    .material-symbols-rounded,
    span[class*="material"] {
        font-family: 'Material Symbols Rounded' !important;
    }

    /* 전체 배경: 눈이 포근하게 쉬는 따뜻한 밀크 크림 (#fbf9f5) */
    .stApp,
    section[data-testid="stMain"],
    [data-testid="stAppViewContainer"] {
        background-color: #fbf9f5 !important;
        color: #4a443f !important;
    }

    /* ==================== 사이드바: 몽글몽글 크림 세이지 클라우드 ==================== */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f3f7f2 0%, #f8f6f0 100%) !important;
        border-right: 1.5px solid #e4ebe2 !important;
    }

    div[data-testid="stSidebarNav"] {
        display: none !important;
    }

    section[data-testid="stSidebar"] button[data-testid="stBaseButton-headerNoPadding"],
    section[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] button {
        background-color: #ffffff !important;
        border: 1.5px solid #e2e8df !important;
        border-radius: 14px !important;
        box-shadow: 0 2px 8px rgba(107, 144, 128, 0.08) !important;
    }

    /* 사이드바 로그인/회원가입 몽글몽글 필(Pill) 탭 */
    section[data-testid="stSidebar"] div[data-testid="stTabs"] [data-baseweb="tab-list"] {
        background-color: #e9efe7 !important;
        border-radius: 999px !important;
        padding: 4px !important;
        gap: 4px !important;
        border-bottom: none !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTabs"] [data-baseweb="tab-highlight"],
    section[data-testid="stSidebar"] div[data-testid="stTabs"] [data-baseweb="tab-border"] {
        display: none !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTabs"] button[role="tab"] {
        flex: 1 !important;
        border-radius: 999px !important;
        padding: 6px 12px !important;
        font-size: 13.5px !important;
        font-weight: 700 !important;
        color: #5c6b62 !important;
        background: transparent !important;
        border: none !important;
        transition: all 0.2s ease !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
        background-color: #6b9080 !important;
        color: #ffffff !important;
        box-shadow: 0 3px 10px rgba(107, 144, 128, 0.25) !important;
    }

    /* 사이드바 구름 카드 */
    section[data-testid="stSidebar"] div[data-testid="stForm"],
    section[data-testid="stSidebar"] div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #ffffff !important;
        border: 1.5px solid #e4ebe2 !important;
        border-radius: 22px !important;
        padding: 16px 15px !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
        box-shadow: 0 6px 20px rgba(107, 144, 128, 0.05) !important;
    }

    section[data-testid="stSidebar"] div[data-testid="stTextInput"] > div > div {
        border-radius: 999px !important;
        border: 1.5px solid #e0e7de !important;
        background-color: #fcfbf9 !important;
        padding-left: 12px !important;
        padding-right: 12px !important;
        min-height: 40px !important;
        box-sizing: border-box !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTextArea"] > div > div {
        border-radius: 18px !important;
        border: 1.5px solid #e0e7de !important;
        background-color: #fcfbf9 !important;
        padding: 8px 12px !important;
        box-sizing: border-box !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTextInput"] > div > div:focus-within,
    section[data-testid="stSidebar"] div[data-testid="stTextArea"] > div > div:focus-within {
        border-color: #6b9080 !important;
        box-shadow: 0 0 0 3px rgba(107, 144, 128, 0.14) !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTextInput"] label p,
    section[data-testid="stSidebar"] div[data-testid="stTextArea"] label p {
        font-size: 13px !important;
        font-weight: 700 !important;
        color: #4a5950 !important;
        margin-left: 4px !important;
    }

    /* 사이드바 로그인/회원가입 몽글 필 버튼 */
    section[data-testid="stSidebar"] div[data-testid="stTabs"] div[data-testid="stFormSubmitButton"] > button {
        width: 100% !important;
        border-radius: 999px !important;
        min-height: 40px !important;
        height: 40px !important;
        font-size: 13.5px !important;
        font-weight: 700 !important;
        background-color: #6b9080 !important;
        border: none !important;
        color: #ffffff !important;
        box-shadow: 0 4px 12px rgba(107, 144, 128, 0.22) !important;
        margin-top: 6px !important;
        transition: all 0.18s ease !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stTabs"] div[data-testid="stFormSubmitButton"] > button:hover {
        background-color: #587c6c !important;
        transform: translateY(-1px);
    }

    /* 상태메세지 '저장' 버튼: 입력창 아래 우측에 아담하고 몽글하게 배치 */
    section[data-testid="stSidebar"] div[data-testid="stForm"] div[data-testid="stFormSubmitButton"] {
        display: flex !important;
        justify-content: flex-end !important;
        width: 100% !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stForm"] div[data-testid="stFormSubmitButton"] > button {
        width: auto !important;
        min-width: 66px !important;
        height: 30px !important;
        min-height: 30px !important;
        padding: 0 15px !important;
        margin-top: 4px !important;
        font-size: 12px !important;
        font-weight: 700 !important;
        border-radius: 999px !important;
        background-color: #6b9080 !important;
        border: none !important;
        color: #ffffff !important;
        box-shadow: 0 2px 8px rgba(107, 144, 128, 0.2) !important;
        transition: all 0.16s ease !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stForm"] div[data-testid="stFormSubmitButton"] > button:hover {
        background-color: #587c6c !important;
    }

    /* 로그아웃 버튼: 포근한 크림 아웃라인 필 버튼 */
    section[data-testid="stSidebar"] div.st-key-sidebar_logout_btn button {
        width: 100% !important;
        border-radius: 999px !important;
        min-height: 38px !important;
        height: 38px !important;
        font-size: 13px !important;
        font-weight: 700 !important;
        background-color: #ffffff !important;
        border: 1.5px solid #dce5da !important;
        color: #5c6b62 !important;
        margin-top: 8px !important;
        box-shadow: 0 2px 6px rgba(0, 0, 0, 0.02) !important;
    }
    section[data-testid="stSidebar"] div.st-key-sidebar_logout_btn button:hover {
        background-color: #eef4ed !important;
        color: #3f5247 !important;
        border-color: #b8cbbd !important;
    }

    /* ==================== 숨김 동기화 트리거 완전 제거 ==================== */
    div.st-key-subj_refresh_trigger,
    div[class*="st-key-db_sync_input_"],
    div[data-testid="stElementContainer"]:has(input[aria-label="db_sync"]) {
        position: fixed !important;
        left: -9999px !important;
        top: -9999px !important;
        width: 0 !important;
        height: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        overflow: hidden !important;
        opacity: 0 !important;
        pointer-events: none !important;
    }

    /* ==================== 본문 상단 헤더: Streamlit 기본 사이드바 접기(<<) / 펼치기(>>) 동일 스타일 복원 ==================== */
    header[data-testid="stHeader"] {
        background: transparent !important;
        height: 2.8rem !important;
        pointer-events: none !important;
        z-index: 1000010 !important;
    }
    header[data-testid="stHeader"] [data-testid="stToolbar"],
    header[data-testid="stHeader"] [data-testid="stSidebarCollapsedControl"],
    header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"],
    header[data-testid="stHeader"] button,
    div[data-testid="stSidebarCollapsedControl"],
    div[data-testid="stExpandSidebarButton"] {
        pointer-events: auto !important;
        visibility: visible !important;
        opacity: 1 !important;
        z-index: 1000020 !important;
    }

    /* 사이드바 펼치기(>>) 버튼도 사이드바 내부 접기(<<) 버튼과 동일한 스타일로 표시 */
    div[data-testid="stSidebarCollapsedControl"] button,
    div[data-testid="stExpandSidebarButton"] button,
    header[data-testid="stHeader"] button[data-testid="stBaseButton-headerNoPadding"] {
        background-color: #ffffff !important;
        border: 1.5px solid #e2e8df !important;
        border-radius: 14px !important;
        box-shadow: 0 2px 8px rgba(107, 144, 128, 0.08) !important;
        color: #4a5950 !important;
    }
    div[data-testid="stSidebarCollapsedControl"] button:hover,
    div[data-testid="stExpandSidebarButton"] button:hover,
    header[data-testid="stHeader"] button[data-testid="stBaseButton-headerNoPadding"]:hover {
        background-color: #eef5ed !important;
        border-color: #9ec0ae !important;
    }

    /* 상단 헤더 줄(>> 펼치기 버튼) 아래부터 본문 1단(시험 목록 ~ 불러오기)이 시작되도록 상단 여백 확보 */
    section[data-testid="stMain"] .block-container {
        padding-top: 2.35rem !important;
        padding-bottom: 0.3rem !important;
        padding-left: 1.2rem !important;
        padding-right: 1.2rem !important;
        max-width: 100% !important;
        position: relative !important;
        z-index: 1 !important;
    }

    section[data-testid="stMain"] div[data-testid="stHorizontalBlock"]:first-of-type {
        padding-right: 0 !important;
    }

    div[data-testid="stVerticalBlock"] > div {
        gap: 0.42rem !important;
    }

    /* 상단 툴바 버튼: 눈이 편안하면서도 또렷한 힐링 세이지 톤 */
    section[data-testid="stMain"] div[data-testid="stButton"],
    section[data-testid="stMain"] div[data-testid="stPopover"] {
        width: 100% !important;
        display: flex !important;
        align-items: center !important;
    }
    section[data-testid="stMain"] div[data-testid="stButton"] > button,
    section[data-testid="stMain"] div[data-testid="stPopover"] button {
        width: 100% !important;
        min-height: 33px !important;
        height: 33px !important;
        max-height: 33px !important;
        padding: 0 13px !important;
        margin: 0 !important;
        font-size: 12px !important;
        font-weight: 700 !important;
        line-height: 1 !important;
        white-space: nowrap !important;
        border-radius: 999px !important;
        border: 1.5px solid #dce5da !important;
        background-color: #ffffff !important;
        color: #46594e !important;
        box-shadow: 0 2px 6px rgba(107, 144, 128, 0.06) !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 4px !important;
        cursor: pointer !important;
        transition: all 0.16s ease !important;
        box-sizing: border-box !important;
    }
    section[data-testid="stMain"] div[data-testid="stPopover"] button p,
    section[data-testid="stMain"] div[data-testid="stButton"] > button p {
        font-size: 12px !important;
        font-weight: 700 !important;
        line-height: 1 !important;
        margin: 0 !important;
        color: inherit !important;
    }
    section[data-testid="stMain"] div[data-testid="stButton"] > button:disabled,
    section[data-testid="stMain"] div[data-testid="stPopover"] button:disabled {
        cursor: not-allowed !important;
        opacity: 0.55 !important;
    }
    section[data-testid="stMain"] div[data-testid="stButton"] > button:hover:not(:disabled),
    section[data-testid="stMain"] div[data-testid="stPopover"] button:hover:not(:disabled) {
        background-color: #eef5ed !important;
        border-color: #9ec0ae !important;
        color: #355243 !important;
        transform: translateY(-0.5px);
    }

    /* 포인트 버튼 ('추가'): 따뜻한 힐링 세이지 그린 */
    section[data-testid="stMain"] div[data-testid="stButton"] > button[kind="primary"],
    section[data-testid="stMain"] div[data-testid="stButton"] > button[kind="primary"]:disabled {
        background-color: #6b9080 !important;
        border: none !important;
        color: #ffffff !important;
        box-shadow: 0 3px 8px rgba(107, 144, 128, 0.22) !important;
    }
    section[data-testid="stMain"] div[data-testid="stButton"] > button[kind="primary"]:hover:not(:disabled) {
        background-color: #587c6c !important;
        color: #ffffff !important;
    }

    /* 2단 시험 일정 추가 바: 몽글몽글 구름형 화이트 카드 */
    section[data-testid="stMain"] div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #ffffff !important;
        border: 1.5px solid #e4ebe2 !important;
        border-radius: 20px !important;
        padding: 0.48rem 0.75rem !important;
        width: 100% !important;
        max-width: 100% !important;
        box-sizing: border-box !important;
        overflow: hidden !important;
        box-shadow: 0 4px 14px rgba(107, 144, 128, 0.05) !important;
    }
    div[data-testid="stVerticalBlockBorderWrapper"] [data-testid="stHorizontalBlock"] {
        align-items: center !important;
        width: 100% !important;
        margin: 0 !important;
    }

    section[data-testid="stMain"] div[data-testid="stTextInput"] > div > div,
    section[data-testid="stMain"] div[data-testid="stDateInput"] > div > div,
    section[data-testid="stMain"] div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
        min-height: 33px !important;
        height: 33px !important;
        max-height: 33px !important;
        font-size: 12px !important;
        border-radius: 999px !important;
        border: 1.5px solid #e0e7de !important;
        background-color: #fcfbf9 !important;
        padding: 0 12px !important;
        display: flex !important;
        align-items: center !important;
        box-sizing: border-box !important;
    }
    section[data-testid="stMain"] div[data-testid="stTextInput"] input,
    section[data-testid="stMain"] div[data-testid="stDateInput"] input {
        min-height: 28px !important;
        height: 28px !important;
        font-size: 12px !important;
        padding: 0 !important;
        margin: 0 !important;
        background: transparent !important;
    }
    section[data-testid="stMain"] div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {
        padding-top: 0 !important;
        padding-bottom: 0 !important;
        display: flex !important;
        align-items: center !important;
    }

    .exam-pill {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 100%;
        height: 33px;
        background-color: #f8ebe6;
        border: 1.5px solid #edd4cb;
        color: #7d5648;
        font-size: 12px;
        font-weight: 700;
        padding: 0 12px;
        border-radius: 999px;
        white-space: nowrap;
        box-sizing: border-box;
    }

    iframe[title="streamlit_components_v1.html_v1"],
    div[data-testid="stElementContainer"]:has(iframe) {
        width: 100% !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==================== 사이드바: 몽글몽글 감성 힐링 계정 & 상태메세지 패널 ====================
with st.sidebar:
    if is_auth:
        st.markdown(
            f"""
            <div style="padding: 6px 4px 12px 4px;">
                <div style="font-size: 22px; font-weight: 800; color: #3f5247; letter-spacing: -0.02em; line-height: 1.3;">{current_username}<br/>플래너 👑</div>
                <div style="display:inline-block; margin-top:6px; padding:3px 10px; border-radius:999px; background:#e9efe7; color:#536b5d; font-size:12px; font-weight:700;">@{current_userid}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 상태메세지 작성 + 아래쪽 아담한 저장 버튼
        with st.form("sidebar_status_form"):
            new_status_input = st.text_area(
                "🌿 오늘의 상태메세지",
                value=current_status_msg,
                placeholder="오늘의 다짐을 적어보세요 ✨",
                max_chars=80,
                height=82,
            )
            save_status_submitted = st.form_submit_button("저장", use_container_width=False)
            if save_status_submitted:
                update_user_status_msg(current_userid, new_status_input)
                st.session_state.user_info["status_msg"] = new_status_input.strip()
                st.toast("상태메세지가 저장되었어요 ✨")
                st.rerun()

        if st.button("로그아웃", use_container_width=True, key="sidebar_logout_btn"):
            st.session_state.logged_in = False
            st.session_state.user_info = None
            st.session_state.pending_action = None
            st.session_state.show_import_box = False
            st.query_params.clear()
            st.rerun()
    else:
        st.markdown(
            """
            <div style="padding: 6px 4px 10px 4px;">
                <div style="font-size: 22px; font-weight: 800; color: #3f5247; letter-spacing: -0.02em;">학습 일정 플래너</div>
                <div style="font-size: 13px; color: #6c7d73; margin-top: 4px; line-height: 1.45;">로그인하면 내 계정에 저장된 일정이 열려요</div>
            </div>
            <div style="background: #ffffff; border: 1.5px solid #e4ebe2; border-radius: 18px; padding: 13px 15px; margin-bottom: 14px; font-size: 12.5px; color: #4a5950; line-height: 1.55; box-shadow: 0 3px 10px rgba(107, 144, 128, 0.04);">
                🔒 현재는 <b>기본 구성 틀 미리보기</b> 상태예요.<br/>
                로그인 후 상태메세지와 나만의 일정을 기록해 보세요.
            </div>
            """,
            unsafe_allow_html=True,
        )
        tab_login, tab_signup = st.tabs(["로그인", "회원가입"])

        with tab_login:
            with st.form("login_form"):
                login_id = st.text_input("아이디", placeholder="아이디 입력")
                login_pw = st.text_input("비밀번호", type="password", placeholder="비밀번호 입력")
                submitted_login = st.form_submit_button("로그인", use_container_width=True, type="primary")
                if submitted_login:
                    user = authenticate_user(login_id, login_pw)
                    if user:
                        st.session_state.logged_in = True
                        st.session_state.user_info = user
                        st.query_params["uid"] = user["userid"]
                        st.rerun()
                    else:
                        st.error("아이디 또는 비밀번호가 일치하지 않습니다.")

        with tab_signup:
            with st.form("signup_form"):
                new_name = st.text_input("이름", placeholder="이름 입력")
                new_id = st.text_input("아이디", placeholder="사용할 아이디 입력")
                new_pw = st.text_input("비밀번호", type="password", placeholder="비밀번호 입력")
                new_pw2 = st.text_input("비밀번호 확인", type="password", placeholder="비밀번호 재입력")
                submitted_signup = st.form_submit_button("회원가입", use_container_width=True)
                if submitted_signup:
                    if new_pw != new_pw2:
                        st.error("비밀번호가 서로 일치하지 않습니다.")
                    else:
                        ok, msg = register_user(new_name, new_id, new_pw)
                        if ok:
                            st.success(msg)
                        else:
                            st.error(msg)

    if hasattr(_dbh, "get_github_sync_status"):
        gh_ok, gh_msg = _dbh.get_github_sync_status()
        badge_bg = "#eef5ed" if gh_ok else "#fdf2f2"
        badge_bd = "#cfe0cd" if gh_ok else "#f2c6c6"
        badge_fg = "#3f5247" if gh_ok else "#9b2c2c"
        st.markdown(
            f'<div style="margin-top:12px; padding:7px 11px; border-radius:12px; background:{badge_bg}; border:1px solid {badge_bd}; color:{badge_fg}; font-size:11px; line-height:1.4;">☁️ <b>DB 동기화:</b> {gh_msg}</div>',
            unsafe_allow_html=True,
        )

# ==================== 본문 최상단 1단 컨트롤 바 ====================
top_cols = st.columns([1.35, 1.35, 1.0, 1.15, 1.0, 1.0], gap="small")

with top_cols[0]:
    today_str = date.today().isoformat()
    user_exams = extract_exams_from_planner(db_planner_obj) if is_auth else []
    upcoming = sorted([ex for ex in user_exams if ex["date"] >= today_str], key=lambda x: x["date"])
    if is_auth and upcoming:
        d0 = date.fromisoformat(upcoming[0]["date"])
        diff = (d0 - date.today()).days
        dday_badge = "D-Day" if diff == 0 else f"D-{diff}"
        pop_label = f"시험 목록 ({dday_badge})"
    else:
        pop_label = "시험 목록 / D-Day"

    with st.popover(pop_label, use_container_width=True, disabled=not is_auth):
        st.markdown("**전체 시험 · 주요 일정 목록**")
        if not upcoming:
            st.caption("등록된 시험·주요 일정이 없습니다.")
        else:
            for ex in upcoming:
                d_target = date.fromisoformat(ex["date"])
                diff = (d_target - date.today()).days
                dday_txt = "D-Day" if diff == 0 else f"D-{diff}"
                c1, c2, c3 = st.columns([1.2, 3.2, 0.8])
                c1.markdown(f"`{dday_txt}`")
                if c2.button(f"{ex['date'][5:].replace('-', '.')} {ex['text']}", key=f"jmp_{ex['id']}", use_container_width=True):
                    st.session_state.pending_action = {"type": "jump_date", "date": ex["date"]}
                    st.rerun()
                if c3.button("✕", key=f"del_{ex['id']}"):
                    remove_exam_from_user_db(current_userid, ex["date"], ex["id"])
                    st.session_state.pending_action = {"type": "delete_exam", "date": ex["date"], "id": ex["id"]}
                    st.rerun()

with top_cols[1]:
    toggle_txt = "일정 추가창 접기 ▲" if st.session_state.show_add_bar else "일정 추가창 펼치기 ▼"
    if st.button(toggle_txt, use_container_width=True, disabled=not is_auth):
        st.session_state.show_add_bar = not st.session_state.show_add_bar
        st.session_state.pending_action = {"type": "set_add_bar", "show": st.session_state.show_add_bar}
        st.rerun()

with top_cols[2]:
    if st.button("프린트", use_container_width=True, disabled=not is_auth):
        st.session_state.pending_action = {"type": "print"}
        st.rerun()

with top_cols[3]:
    if st.button("전체 초기화", use_container_width=True, disabled=not is_auth):
        empty_state = {
            "settings": {
                "viewSpan": "4w",
                "anchorDate": date.today().isoformat(),
                "assignMode": "copy",
                "includeSubjectName": True,
                "leftWidthPercent": 64,
                "showAddBar": True,
            },
            "subjects": [],
            "calendarByDate": {},
        }
        empty_json_str = json.dumps(empty_state, ensure_ascii=False)
        save_user_planner_json(current_userid, empty_json_str)
        st.session_state.pending_action = {"type": "reset_all"}
        st.rerun()

with top_cols[4]:
    if st.button("저장", use_container_width=True, disabled=not is_auth):
        st.session_state.pending_action = {"type": "export_json"}
        st.rerun()

with top_cols[5]:
    if st.button("불러오기", use_container_width=True, disabled=not is_auth):
        st.session_state.show_import_box = not st.session_state.show_import_box
        st.rerun()

# JSON 불러오기 전용 박스 (불러온 즉시 해당 계정의 DB에 영구 저장)
if is_auth and st.session_state.show_import_box:
    with st.container(border=True):
        imp_c1, imp_c2 = st.columns([5.2, 0.8], gap="small")
        with imp_c1:
            uploaded_json = st.file_uploader(
                "저장한 학습일정플래너 JSON 파일을 선택하면 현재 로그인한 계정의 DB에 즉시 저장되고 화면에 반영됩니다.",
                type=["json"],
                key=f"json_uploader_{current_userid}_{st.session_state.uploader_key}",
            )
        with imp_c2:
            st.write("")
            if st.button("닫기", use_container_width=True):
                st.session_state.show_import_box = False
                st.rerun()

        if uploaded_json is not None:
            try:
                raw_bytes = uploaded_json.getvalue()
                loaded_data = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(loaded_data, dict) and "calendarByDate" in loaded_data:
                    if "subjects" not in loaded_data or not isinstance(loaded_data["subjects"], list):
                        loaded_data["subjects"] = []
                    imported_json_str = json.dumps(loaded_data, ensure_ascii=False)
                    save_user_planner_json(current_userid, imported_json_str)
                    st.session_state.pending_action = {"type": "import_json", "data": loaded_data}
                    st.session_state.show_import_box = False
                    st.session_state.uploader_key += 1
                    st.rerun()
                else:
                    st.error("올바른 플래너 JSON 파일 형식이 아닙니다.")
            except Exception as e:
                st.error(f"JSON 파일 읽기 오류: {e}")

# ==================== 하단 메인 워크스페이스 (회원가입한 계정의 DB 데이터를 직접 전달) ====================
template_path = os.path.join(BASE_DIR, "planner_template.html")
with open(template_path, "r", encoding="utf-8") as f:
    html_code = f.read()

body_lock_cls = "" if is_auth else "locked-mode"
initial_db_payload = json.dumps(db_planner_obj, ensure_ascii=False) if (is_auth and db_planner_obj) else "null"
action_payload = json.dumps(st.session_state.pending_action, ensure_ascii=False) if st.session_state.pending_action else "null"

st.session_state.pending_action = None

html_code = html_code.replace("__BODY_LOCK_CLASS__", body_lock_cls)
html_code = html_code.replace("__USER_ID__", current_userid)
html_code = html_code.replace("__DB_SYNC_PORT__", str(DB_SYNC_PORT))
html_code = html_code.replace("__INITIAL_DB_JSON__", initial_db_payload)
html_code = html_code.replace("__PENDING_ACTION_JSON__", action_payload)

if is_auth:
    st.text_input(
        "db_sync",
        key="cloud_db_sync_box",
        on_change=_handle_cloud_planner_sync,
        label_visibility="collapsed",
    )

parent_listener_script = """
<script>
(function() {
  // 첫 페이지 진입 시 1회만 사이드바가 닫혀 있다면 자동으로 펼쳐서 시작 (이후 사용자가 접기 버튼 클릭 시 방해하지 않음)
  if (!window.parent.__strongflwlInitialSidebarChecked) {
    window.parent.__strongflwlInitialSidebarChecked = true;
    setTimeout(function() {
      try {
        const sidebar = window.parent.document.querySelector('section[data-testid="stSidebar"]');
        const isCollapsed = sidebar && sidebar.getAttribute('aria-expanded') === 'false';
        if (isCollapsed) {
          const expandBtn =
            window.parent.document.querySelector('[data-testid="stExpandSidebarButton"] button') ||
            window.parent.document.querySelector('[data-testid="stSidebarCollapsedControl"] button') ||
            window.parent.document.querySelector('header[data-testid="stHeader"] button[data-testid="stBaseButton-headerNoPadding"]');
          if (expandBtn) expandBtn.click();
        }
      } catch (e) {}
    }, 120);
  }

  if (window.__strongflwlTitleListenerAttached) return;
  window.__strongflwlTitleListenerAttached = true;

  window.addEventListener('message', function(event) {
    const data = event.data;
    if (!data) return;
    if (data.type === 'STRONGFLWL_CLEAR_PARENT_TITLE') {
      window.parent.document.title = '\u00A0';
      return;
    }
    if (data.type === 'STRONGFLWL_SAVE_PLANNER') {
      try {
        const inp = window.parent.document.querySelector('input[aria-label="db_sync"]');
        if (inp) {
          const nativeSetter = Object.getOwnPropertyDescriptor(window.parent.HTMLInputElement.prototype, 'value').set;
          nativeSetter.call(inp, data.payload);
          inp.dispatchEvent(new Event('input', { bubbles: true }));
          inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
          inp.dispatchEvent(new Event('change', { bubbles: true }));
        }
      } catch (e) {}
      return;
    }
    if (data.type === 'STRONGFLWL_SUBJECTS_UPDATED') {
      const syncWrap = window.parent.document.querySelector('div.st-key-subj_refresh_trigger button');
      if (syncWrap) {
        syncWrap.click();
      }
    }
  });
})();
</script>
"""

components.html(html_code + parent_listener_script, height=840, scrolling=False)
