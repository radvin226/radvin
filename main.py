# -*- coding: utf-8 -*-
# نسخه کپی سلف‌بات: پاسخگوی خودکار + عضویت خودکار؛ بدون ساعت و فوروارد
import json, sqlite3, time, urllib.request, urllib.parse, os, asyncio, threading, traceback, re, random
import functools, inspect, shutil, contextvars, secrets, math
from contextlib import contextmanager
from urllib.parse import urlparse
from datetime import datetime

# ============================================================
# ⚙️ تنظیمات
# ============================================================
BOT_TOKEN = "71775417:3MQjazDtb3YRBq6SsjajxUAEp0Xc5ke720g"
# 👑 ادمین‌ها: هر ID عددی که اینجا بگذاری یک پنل و یک دیتابیس جدا دارد.
# ID های بیشتر را به این لیست اضافه کن، مثلا: [69560419, 123456789]
ADMIN_IDS = [56597421]
_env_admins = os.environ.get("SPLUS_ADMIN_IDS", "").strip()
if _env_admins:
    ADMIN_IDS = [int(x) for x in re.split(r"[,\s]+", _env_admins) if x.isdigit()]
ADMIN_IDS = list(dict.fromkeys(ADMIN_IDS))
# سازنده به‌صورت پیش‌فرض اولین شناسه ادمین است؛ در صورت نیاز با متغیر محیطی تغییر بده.
CREATOR_ID = int(os.environ.get("SPLUS_CREATOR_ID", str(ADMIN_IDS[0] if ADMIN_IDS else 0)))

def is_admin(uid):
    return uid in ADMIN_IDS
API_BASE  = "https://api.splus.ir/bot{token}"

FORWARD_ENABLED = True
TARGET_CHAT_ID = 777000

# ============================================================
# 🎨 فونت‌های ساعت
# ============================================================
FONTS = {
    "normal":      ("عادی",       "0123456789:"),
    "fullwidth":   ("پهن",        "０１２３４５６７８９："),
    "super":       ("بالانویس",   "⁰¹²³⁴⁵⁶⁷⁸⁹:"),
    "sub":         ("زیرنویس",    "₀₁₂₃₄₅₆₇₈₉:"),
    "bold":        ("ضخیم",       "𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗:"),
    "sansbold":    ("سانس",       "𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵:"),
    "mono":        ("مونو",       "𝟶𝟷𝟸𝟹𝟺𝟻𝟼𝟽𝟾𝟿:"),
    "double":      ("دوخط",       "𝟘𝟙𝟚𝟛𝟜𝟝𝟞𝟟𝟠𝟡:"),
    "circled":     ("دایره",      "⓪①②③④⑤⑥⑦⑧⑨:"),
    "blackcircle": ("توپُر",      "⓿❶❷❸❹❺❻❼❽❾:"),
}

def style_time(t, font_key):
    name, mapping = FONTS.get(font_key, FONTS["normal"])
    out = []
    for ch in t:
        if ch.isdigit():
            out.append(mapping[int(ch)])
        elif ch == ":":
            out.append(mapping[10])
        else:
            out.append(ch)
    return "".join(out)

# ============================================================
# 📁 مسیرها
# ============================================================
try:
    BASE_DIR = os.path.abspath(os.path.dirname(__file__))
except Exception:
    BASE_DIR = os.path.abspath(os.getcwd())

SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
DATA_DIR     = os.path.join(BASE_DIR, "data")      # هر نفر: data/owner_<id>.db
LEGACY_DB    = os.path.join(BASE_DIR, "selfbot.db")  # دیتابیس قدیمی (فقط برای انتقال یک‌باره)
os.makedirs(SESSIONS_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)
LICENSE_DB = os.path.join(DATA_DIR, "licenses.db")

def license_db():
    c = sqlite3.connect(LICENSE_DB, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS licenses(
        code TEXT PRIMARY KEY,
        duration_days INTEGER NOT NULL,
        created_by INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        claimed_by INTEGER,
        claimed_at INTEGER,
        expires_at INTEGER
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS subscriptions(
        user_id INTEGER PRIMARY KEY,
        expires_at INTEGER NOT NULL,
        last_license TEXT
    )""")
    c.commit()
    return c

def subscription_expiry(uid):
    c = license_db()
    row = c.execute("SELECT expires_at FROM subscriptions WHERE user_id=?", (int(uid),)).fetchone()
    c.close()
    return int(row["expires_at"]) if row else 0

def subscription_days_left(uid):
    if is_admin(uid):
        return None
    left = subscription_expiry(uid) - int(time.time())
    return max(0, math.ceil(left / 86400)) if left > 0 else 0

def subscription_active(uid):
    return is_admin(uid) or subscription_expiry(uid) > int(time.time())

def create_license(days, creator_id):
    if int(days) < 1 or int(days) > 36500:
        raise ValueError("مدت باید بین ۱ تا ۳۶۵۰۰ روز باشد.")
    c = license_db()
    for _ in range(10):
        code = "RAD-" + secrets.token_hex(5).upper()
        try:
            c.execute("INSERT INTO licenses(code,duration_days,created_by,created_at) VALUES(?,?,?,?)",
                      (code, int(days), int(creator_id), int(time.time())))
            c.commit()
            c.close()
            return code
        except sqlite3.IntegrityError:
            continue
    c.close()
    raise RuntimeError("ساخت کد یکتا ناموفق بود؛ دوباره تلاش کن.")

def redeem_license(uid, code):
    code = (code or "").strip().upper()
    c = license_db()
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT duration_days,claimed_by FROM licenses WHERE code=?", (code,)).fetchone()
        if not row:
            c.rollback(); return False, "❌ این لایسنس معتبر نیست."
        if row["claimed_by"] is not None:
            c.rollback(); return False, "❌ این لایسنس قبلاً استفاده شده است. هر لایسنس فقط یک‌بار قابل استفاده است."
        now = int(time.time())
        current = c.execute("SELECT expires_at FROM subscriptions WHERE user_id=?", (int(uid),)).fetchone()
        base = max(now, int(current["expires_at"]) if current else now)
        expiry = base + int(row["duration_days"]) * 86400
        c.execute("UPDATE licenses SET claimed_by=?,claimed_at=?,expires_at=? WHERE code=? AND claimed_by IS NULL",
                  (int(uid), now, expiry, code))
        if c.total_changes < 1:
            c.rollback(); return False, "❌ استفاده از این لایسنس ممکن نشد؛ دوباره تلاش کن."
        c.execute("INSERT INTO subscriptions(user_id,expires_at,last_license) VALUES(?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET expires_at=excluded.expires_at,last_license=excluded.last_license",
                  (int(uid), expiry, code))
        c.commit()
        return True, f"✅ لایسنس فعال شد؛ اشتراک شما تا {datetime.fromtimestamp(expiry).strftime('%Y-%m-%d %H:%M')} معتبر است."
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def subscription_line(uid):
    if is_admin(uid):
        return "♾️ اشتراک: <b>نامحدود (سازنده/ادمین)</b>"
    days = subscription_days_left(uid)
    if days:
        return f"📅 روزهای باقی‌مانده اشتراک: <b>{days} روز</b>"
    return "🔒 اشتراک فعال نیست. برای دریافت پنل، کد لایسنس را ارسال کن."

# ============================================================
# 🧩 جداسازی دیتابیس: هر ID (ادمین یا کاربر) فایل دیتابیس خودش را دارد
# ============================================================
CURRENT_OWNER = contextvars.ContextVar("current_owner", default=None)
_db_ready = set()

def owner_db_path(owner_id):
    return os.path.join(DATA_DIR, f"owner_{int(owner_id)}.db")

def _owner_or_raise():
    o = CURRENT_OWNER.get()
    if o is None:
        raise RuntimeError("owner context is not set")
    return o

@contextmanager
def as_owner(owner_id):
    token = CURRENT_OWNER.set(int(owner_id))
    try:
        yield
    finally:
        CURRENT_OWNER.reset(token)

def owner_scoped(param="uid"):
    """قبل از اجرای تابع، دیتابیس همان uid فعال می‌شود."""
    def deco(fn):
        sig = inspect.signature(fn)
        def _who(a, k):
            return sig.bind_partial(*a, **k).arguments[param]
        if asyncio.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def aw(*a, **k):
                with as_owner(_who(a, k)):
                    return await fn(*a, **k)
            return aw
        @functools.wraps(fn)
        def w(*a, **k):
            with as_owner(_who(a, k)):
                return fn(*a, **k)
        return w
    return deco

print(f"📁 BASE_DIR: {BASE_DIR}")

# ============================================================
# 📚 splusthon
# ============================================================
LIB_OK = False
LIB_ERR = ""
UpdateProfileRequest = None
events = None

try:
    from splusthon import SoroushClient, functions, events
    from splusthon.sessions import StringSession
    try:
        from splusthon.tl.functions.account import UpdateProfileRequest
    except ImportError:
        try:
            from splusthon.functions.account import UpdateProfileRequest
        except ImportError:
            UpdateProfileRequest = None
    LIB_OK = True
except Exception as e:
    LIB_ERR = str(e)

# ─── import برای تغییر نام گروه ───
_EditTitleChannel = None
_EditTitleBasic = None
if LIB_OK:
    try:
        from splusthon.tl.functions.channels import EditTitleRequest as _EditTitleChannel
    except Exception:
        try:
            from splusthon.functions.channels import EditTitleRequest as _EditTitleChannel
        except Exception:
            pass
    try:
        from splusthon.tl.functions.messages import EditChatTitleRequest as _EditTitleBasic
    except Exception:
        try:
            from splusthon.functions.messages import EditChatTitleRequest as _EditTitleBasic
        except Exception:
            pass

# ============================================================
# 🌐 API ربات
# ============================================================
def api(method, **params):
    url = API_BASE.format(token=BOT_TOKEN) + "/" + method
    for k, v in list(params.items()):
        if isinstance(v, (dict, list)):
            params[k] = json.dumps(v, ensure_ascii=False)
    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(url, data=data)
    try:
        with urllib.request.urlopen(req, timeout=70) as r:
            raw = r.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else None
    except Exception as e:
        print(f"[API ERR] {method}: {e}")
        return None

def send(chat_id, text, reply_markup=None):
    p = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if reply_markup: p["reply_markup"] = reply_markup
    return api("sendMessage", **p)

def edit(chat_id, mid, text, reply_markup=None):
    p = {"chat_id": chat_id, "message_id": mid, "text": text, "parse_mode": "HTML"}
    if reply_markup: p["reply_markup"] = reply_markup
    return api("editMessageText", **p)

def answer_cb(cb_id, text=None, alert=False):
    p = {"callback_query_id": cb_id}
    if text:
        p["text"] = text; p["show_alert"] = alert
    return api("answerCallbackQuery", **p)

def get_updates(offset=None, timeout=30):
    p = {"timeout": timeout}
    if offset is not None: p["offset"] = offset
    return api("getUpdates", **p)

# ============================================================
# 🗄️ دیتابیس
# ============================================================
def db():
    owner = _owner_or_raise()
    if owner not in _db_ready:
        _db_ready.add(owner)
        db_init()
    c = sqlite3.connect(owner_db_path(owner))
    c.row_factory = sqlite3.Row
    return c

def db_init():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS accounts(
        user_id INTEGER PRIMARY KEY,
        phone TEXT,
        session_path TEXT,
        session_string TEXT,
        first_name TEXT DEFAULT '',
        name_prefix TEXT DEFAULT '',
        clock_font TEXT DEFAULT 'normal',
        is_active INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS responder_settings(
        user_id INTEGER NOT NULL,
        setting_key TEXT NOT NULL,
        setting_value TEXT NOT NULL,
        PRIMARY KEY(user_id, setting_key)
    );
    CREATE TABLE IF NOT EXISTS responder_seen_links(
        user_id INTEGER NOT NULL,
        invite_url TEXT NOT NULL,
        status TEXT DEFAULT 'pending',
        details TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(user_id, invite_url)
    );
    CREATE TABLE IF NOT EXISTS responder_seen_messages(
        user_id INTEGER NOT NULL,
        message_key TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(user_id, message_key)
    );
    CREATE TABLE IF NOT EXISTS admin_reply_rules(
        rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
        trigger_text TEXT NOT NULL,
        answer_text TEXT NOT NULL,
        enabled INTEGER DEFAULT 1,
        delay_min INTEGER DEFAULT 180,
        delay_max INTEGER DEFAULT 300
    );
    CREATE TABLE IF NOT EXISTS responder_sent_replies(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        rule_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, chat_id, message_id)
    );
    CREATE TABLE IF NOT EXISTS group_clocks(
        chat_id INTEGER PRIMARY KEY,
        uid INTEGER,
        chat_title TEXT DEFAULT '',
        base_name TEXT DEFAULT '',
        prefix TEXT DEFAULT '',
        font_key TEXT DEFAULT 'normal',
        is_active INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    # مهاجرت امن دیتابیس‌های قدیمی: CREATE TABLE IF NOT EXISTS ستون‌های
    # جدول موجود را به‌روزرسانی نمی‌کند؛ بنابراین ستون‌های موردنیاز را جداگانه اضافه می‌کنیم.
    migrations = {
        "accounts": [
            ("phone", "TEXT"),
            ("session_path", "TEXT"),
            ("session_string", "TEXT"),
            ("first_name", "TEXT DEFAULT ''"),
            ("name_prefix", "TEXT DEFAULT ''"),
            ("clock_font", "TEXT DEFAULT 'normal'"),
            ("is_active", "INTEGER DEFAULT 0"),
            ("created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
        ],
        "admin_reply_rules": [
            ("delay_min", "INTEGER DEFAULT 180"),
            ("delay_max", "INTEGER DEFAULT 300"),
        ],
        "group_clocks": [
            ("uid", "INTEGER"),
            ("chat_title", "TEXT DEFAULT ''"),
            ("base_name", "TEXT DEFAULT ''"),
            ("prefix", "TEXT DEFAULT ''"),
            ("font_key", "TEXT DEFAULT 'normal'"),
            ("is_active", "INTEGER DEFAULT 0"),
            ("created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
        ],
    }
    for table, columns in migrations.items():
        existing = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, sql_type in columns:
            if col not in existing:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {sql_type}")
    c.commit()
    # بار اول، قوانین پیش‌فرض پاسخگو را وارد کن
    if c.execute("SELECT COUNT(*) FROM admin_reply_rules").fetchone()[0] == 0:
        for words, answer in REPLIES:
            for word in words:
                c.execute("INSERT INTO admin_reply_rules(trigger_text,answer_text,enabled) VALUES(?,?,1)", (word, answer))
    c.commit(); c.close()


# ============================================================
# 🤖 پاسخگوی خودکار + عضویت خودکار لینک‌ها
# ============================================================
MIN_REPLY_DELAY = 180
MAX_REPLY_DELAY = 300
REPLIES = [
    (("سلام",), "سلام 😙"),
    (("خوبی", "خوبی؟"), "مرسی، تو چطوری؟ 😉"),
    (("چطوری",), "خوبم، تو خوبی؟ 😎"),
    (("چه خبر",), "خبر خاصی نیست 😂"),
    (("فدات", "قربونت"), "فدات ❤️"),
    (("رباتی", "ربات", "بات"), "خودت رباتی 🗿"),
    (("هعی",), "هعی 😐"),
    (("عجب",), "آره واقعاً 😅"),
    (("ممبر",), "بفرما 😄"),
    (("لینکدونی",), "چی لازم داری؟ 🙂"),
]
LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:splus\.ir|soroushplus\.com)/[^\s<>\]\[()،؛]+",
    re.IGNORECASE,
)
# فقط کدهای دعوت خصوصی؛ لینک‌های عمومی و مسیر joinchannel عمداً پشتیبانی نمی‌شوند.
INVITE_RE = re.compile(r"(?:joingroup/|joinchat/|\+)([A-Za-z0-9_-]{6,})", re.I)


def normalize_responder(value):
    value = str(value or "").translate(str.maketrans({"ي": "ی", "ك": "ک", "ى": "ی"}))
    return " ".join(value.replace("\u200c", " ").lower().split())


def get_reply_rules():
    c = db()
    try:
        return c.execute("SELECT rule_id,trigger_text,answer_text,enabled,delay_min,delay_max FROM admin_reply_rules ORDER BY rule_id").fetchall()
    finally:
        c.close()

def find_responder_reply(message):
    text = normalize_responder(message)
    for rule in get_reply_rules():
        if rule["enabled"] and normalize_responder(rule["trigger_text"]) in text:
            return rule
    return None

def get_reply_delay():
    try:
        return int(get_feature(0, "reply_delay", "180:300").split(":")[0]), int(get_feature(0, "reply_delay", "180:300").split(":")[1])
    except Exception:
        return 180, 300


@owner_scoped("uid")
def get_feature(uid, key, default="1"):
    c = db()
    try:
        row = c.execute(
            "SELECT setting_value FROM responder_settings WHERE user_id=? AND setting_key=?",
            (int(uid), key),
        ).fetchone()
        return row[0] if row else default
    finally:
        c.close()


@owner_scoped("uid")
def set_feature(uid, key, value):
    c = db()
    try:
        c.execute(
            "INSERT OR REPLACE INTO responder_settings(user_id,setting_key,setting_value) VALUES(?,?,?)",
            (int(uid), key, str(value)),
        )
        c.commit()
    finally:
        c.close()


def extract_soroush_links(message):
    found = []
    for raw in LINK_RE.findall(str(message or "")):
        raw = raw.rstrip(".,!?؛،:')\\\"]}")
        if not raw.lower().startswith(("http://", "https://")):
            raw = "https://" + raw
        if raw not in found:
            found.append(raw)
    return found


async def join_soroush_link(client, link):
    """فقط با لینک دعوت خصوصیِ گروه عضو می‌شود؛ کانال و لینک عمومی رد می‌شوند."""
    from splusthon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest

    parsed = urlparse(link if "://" in link else "https://" + link)
    path = (parsed.path or "").strip("/")
    invite = INVITE_RE.search(path)
    if not invite:
        raise ValueError("فقط لینک دعوت خصوصی گروه پشتیبانی می‌شود")

    invite_hash = invite.group(1)
    preview = await client(CheckChatInviteRequest(invite_hash))
    # لینک دعوت می‌تواند متعلق به کانال باشد؛ فقط megagroup مجاز است.
    chats = list(getattr(preview, "chats", None) or [])
    already_chat = getattr(preview, "chat", None)
    if already_chat is not None:
        chats.append(already_chat)
    is_group = bool(getattr(preview, "megagroup", False)) and not bool(getattr(preview, "broadcast", False))
    is_group = is_group or any(
        bool(getattr(ch, "megagroup", False)) and not bool(getattr(ch, "broadcast", False))
        for ch in chats
    )
    if not is_group:
        raise ValueError("این لینک گروه خصوصی نیست یا مربوط به کانال است")
    return await client(ImportChatInviteRequest(invite_hash))


@owner_scoped("uid")
async def process_soroush_link(uid, client, link):
    c = db()
    try:
        exists = c.execute(
            "SELECT 1 FROM responder_seen_links WHERE user_id=? AND invite_url=?",
            (int(uid), link),
        ).fetchone()
        if exists:
            return
        c.execute(
            "INSERT INTO responder_seen_links(user_id,invite_url,status) VALUES(?,?,?)",
            (int(uid), link, "pending"),
        )
        c.commit()
    except sqlite3.IntegrityError:
        return
    finally:
        c.close()
    try:
        await join_soroush_link(client, link)
        status, detail = "joined", "عضویت انجام شد"
        print(f"✅ [{uid}] عضویت خودکار: {link}", flush=True)
    except Exception as exc:
        status, detail = "failed", repr(exc)[:300]
        print(f"⚠️ [{uid}] عضویت ناموفق: {link} | {detail}", flush=True)
    c = db()
    try:
        c.execute(
            "UPDATE responder_seen_links SET status=?,details=? WHERE user_id=? AND invite_url=?",
            (status, detail, int(uid), link),
        )
        c.commit()
    finally:
        c.close()


@owner_scoped("uid")
async def delayed_responder_reply(uid, client, chat_id, message_id, rule):
    delay = random.randint(int(rule["delay_min"] or 0), int(rule["delay_max"] or 0))
    print(f"⏳ [{uid}] پاسخ قانون {rule['rule_id']} تا {delay} ثانیه دیگر", flush=True)
    await asyncio.sleep(delay)
    if get_feature(uid, "reply_enabled") != "1":
        return
    try:
        sent = await client.send_message(chat_id, rule["answer_text"], reply_to=message_id)
        sent_id = getattr(sent, "id", None)
        if sent_id:
            c = db()
            try:
                c.execute(
                    "INSERT OR IGNORE INTO responder_sent_replies(user_id,rule_id,chat_id,message_id) VALUES(?,?,?,?)",
                    (int(uid), int(rule["rule_id"]), int(chat_id), int(sent_id)),
                )
                c.commit()
            finally:
                c.close()
        print(f"✅ [{uid}] پاسخ خودکار قانون {rule['rule_id']} ارسال شد", flush=True)
    except Exception as exc:
        # اگر ارسال پیام به‌دلیل نداشتن مجوز ممکن نبود، به پیام اصلی 👍 واکنش بده.
        error_text = str(exc).lower()
        permission_error = any(word in error_text for word in (
            "forbidden", "not enough rights", "not enough permission",
            "permission denied", "write forbidden", "send messages",
            "ارسال پیام", "دسترسی ارسال", "مجاز نیست"
        ))
        if permission_error:
            try:
                react = getattr(client, "send_reaction", None)
                if not callable(react):
                    react = getattr(client, "add_reaction", None)
                if not callable(react):
                    raise AttributeError("این نسخه از splusthon متد send_reaction یا add_reaction ندارد")

                # سازگاری با امضاهای رایج متدهای ری‌اکشن
                try:
                    await react(chat_id, message_id, "👍")
                except TypeError:
                    try:
                        await react(chat_id=chat_id, message_id=message_id, reaction="👍")
                    except TypeError:
                        await react(chat_id, message_id, reaction="👍")

                print(f"✅ [{uid}] ارسال پیام مجاز نبود؛ واکنش 👍 ثبت شد", flush=True)
            except Exception as reaction_exc:
                print(f"⚠️ [{uid}] ارسال پیام ناموفق بود و ری‌اکشن هم ثبت نشد: {reaction_exc}", flush=True)
        else:
            print(f"⚠️ [{uid}] خطای ارسال پاسخ: {exc}", flush=True)


async def edit_previous_rule_replies(rule_id, new_answer):
    """ویرایش پیام‌های قبلیِ ثبت‌شده برای این قانون در حساب‌های فعال."""
    c = db()
    try:
        rows = c.execute(
            "SELECT user_id,chat_id,message_id FROM responder_sent_replies WHERE rule_id=?",
            (int(rule_id),),
        ).fetchall()
    finally:
        c.close()
    changed = 0
    for row in rows:
        account = running.get(int(row["user_id"]))
        if not account or not account.get("client"):
            continue
        try:
            await account["client"].edit_message(int(row["chat_id"]), int(row["message_id"]), new_answer)
            changed += 1
        except Exception as exc:
            print(f"⚠️ ویرایش پیام قبلی ناموفق [{row['user_id']}:{row['message_id']}]: {exc}", flush=True)
    return changed


def parse_rule_input(text):
    parts = [x.strip() for x in text.split("|", 2)]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError("قالب: عبارت|پاسخ|حداقل-حداکثر ثانیه")
    if len(parts) == 2 or not parts[2]:
        low, high = 180, 300
    else:
        low, high = [int(x.strip()) for x in parts[2].split("-", 1)]
    if low < 0 or high < low or high > 86400:
        raise ValueError("زمان باید از صفر تا ۸۶۴۰۰ و حداکثر بزرگ‌تر یا مساوی حداقل باشد")
    return parts[0], parts[1], low, high


@owner_scoped("uid")
def remember_responder_message(uid, message_key):
    c = db()
    try:
        c.execute(
            "INSERT INTO responder_seen_messages(user_id,message_key) VALUES(?,?)",
            (int(uid), str(message_key)),
        )
        c.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        c.close()


@owner_scoped("uid")
def responder_status_text(uid):
    return (
        "🤖 وضعیت پاسخگو\n"
        f"پاسخگو: {'🟢 روشن' if get_feature(uid, 'reply_enabled') == '1' else '🔴 خاموش'}\n"
        f"عضویت خودکار: {'🟢 روشن' if get_feature(uid, 'join_enabled') == '1' else '🔴 خاموش'}\n\n"
        "دستورها در سروش:\n"
        "پاسخگو روشن / پاسخگو خاموش\n"
        "عضویت روشن / عضویت خاموش\n"
        "وضعیت / راهنما"
    )

@owner_scoped("uid")
def get_acc(uid):
    c = db()
    r = c.execute("SELECT * FROM accounts WHERE user_id=?", (uid,)).fetchone()
    c.close()
    return r

@owner_scoped("uid")
def upsert_acc(uid, **kw):
    c = db()
    acc = c.execute("SELECT * FROM accounts WHERE user_id=?", (uid,)).fetchone()
    if not acc:
        c.execute("INSERT INTO accounts(user_id) VALUES(?)", (uid,))
        c.commit()
    for k, v in kw.items():
        c.execute(f"UPDATE accounts SET {k}=? WHERE user_id=?", (v, uid))
    c.commit(); c.close()

def all_active_accounts():
    c = db()
    rows = c.execute("SELECT * FROM accounts WHERE is_active=1").fetchall()
    c.close()
    return rows

def all_accounts():
    c = db()
    rows = c.execute("SELECT * FROM accounts ORDER BY created_at DESC").fetchall()
    c.close()
    return rows

@owner_scoped("uid")
def delete_account(uid):
    c = db()
    c.execute("DELETE FROM accounts WHERE user_id=?", (uid,))
    c.commit(); c.close()

def count_accounts():
    c = db()
    n = c.execute("SELECT COUNT(*) AS n FROM accounts").fetchone()["n"]
    active = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE is_active=1").fetchone()["n"]
    c.close()
    return n, active

def phone_in_use(phone, exclude_uid=None):
    if not phone: return None
    c = db()
    phone_norm = phone.strip().replace(" ", "")
    if exclude_uid:
        r = c.execute(
            "SELECT user_id, phone, first_name FROM accounts "
            "WHERE REPLACE(phone,' ','')=? AND user_id!=?",
            (phone_norm, exclude_uid)).fetchone()
    else:
        r = c.execute(
            "SELECT user_id, phone, first_name FROM accounts "
            "WHERE REPLACE(phone,' ','')=?",
            (phone_norm,)).fetchone()
    c.close()
    return r if r else None

@owner_scoped("uid")
def chat_has_account(uid):
    acc = get_acc(uid)
    if not acc: return None
    return (acc["phone"] or "").strip() or None

@owner_scoped("uid")
def admin_reset_user(uid):
    try:
        stop_all(uid)
    except: pass
    try:
        sp = get_session_path(uid)
        for ext in ("", ".session", ".session-journal"):
            p = sp + ext
            if os.path.exists(p): os.remove(p)
    except: pass
    delete_account(uid)
    return True

@owner_scoped("uid")
def has_session(uid):
    acc = get_acc(uid)
    if not acc: return False
    return bool((acc["phone"] or "").strip() and session_exists(uid))

# ============================================================
# 👥 توابع DB برای ساعت گروهی
# ============================================================
def get_group(chat_id):
    c = db()
    r = c.execute("SELECT * FROM group_clocks WHERE chat_id=?", (chat_id,)).fetchone()
    c.close()
    return r

def upsert_group(chat_id, **kw):
    c = db()
    r = c.execute("SELECT chat_id FROM group_clocks WHERE chat_id=?", (chat_id,)).fetchone()
    if not r:
        c.execute("INSERT INTO group_clocks(chat_id) VALUES(?)", (chat_id,))
        c.commit()
    for k, v in kw.items():
        c.execute(f"UPDATE group_clocks SET {k}=? WHERE chat_id=?", (v, chat_id))
    c.commit(); c.close()

def all_groups():
    c = db()
    r = c.execute("SELECT * FROM group_clocks ORDER BY created_at DESC").fetchall()
    c.close()
    return r

def delete_group(chat_id):
    c = db()
    c.execute("DELETE FROM group_clocks WHERE chat_id=?", (chat_id,))
    c.commit(); c.close()

@owner_scoped("uid")
def groups_of_uid(uid):
    c = db()
    r = c.execute("SELECT * FROM group_clocks WHERE uid=? AND is_active=1", (uid,)).fetchall()
    c.close()
    return r

# ============================================================
# 🔁 حلقه asyncio
# ============================================================
splus_loop = asyncio.new_event_loop()

def _run_loop():
    asyncio.set_event_loop(splus_loop)
    splus_loop.run_forever()

threading.Thread(target=_run_loop, daemon=True).start()

def run_async(coro, timeout=120):
    fut = asyncio.run_coroutine_threadsafe(coro, splus_loop)
    try:
        return fut.result(timeout=timeout)
    except Exception as e:
        return ("error", str(e))

# ============================================================
# 🔐 Selfbot - لاگین
# ============================================================
pending = {}
running = {}

@owner_scoped("uid")
def get_session_path(uid):
    return os.path.join(SESSIONS_DIR, f"acc_{uid}")

@owner_scoped("uid")
def session_exists(uid):
    base = get_session_path(uid)
    for ext in ("", ".session", ".session-journal"):
        if os.path.exists(base + ext):
            return True
    try:
        acc = get_acc(uid)
        if acc:
            s = (acc["session_string"] or "").strip()
            if s:
                return True
    except: pass
    return False

@owner_scoped("uid")
def get_session_string(uid):
    try:
        acc = get_acc(uid)
        if acc:
            s = (acc["session_string"] or "").strip()
            if s:
                return s
    except: pass

    session_path = get_session_path(uid)
    if os.path.exists(session_path):
        try:
            with open(session_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    return content
        except: pass
    return None

@owner_scoped("uid")
def save_session_to_file(uid, session_str):
    try:
        session_path = get_session_path(uid)
        with open(session_path, "w", encoding="utf-8") as f:
            f.write(session_str)
        print(f"💾 [{uid}] سشن روی دیسک ذخیره شد.")
    except Exception as e:
        print(f"⚠️ save file err: {e}")

@owner_scoped("uid")
async def _send_code_async(uid, phone, keep_old_session=False):
    if not LIB_OK:
        return "error", f"splusthon نصب نیست: {LIB_ERR}"
    session_path = get_session_path(uid)

    if not keep_old_session:
        for ext in ("", ".session", ".session-journal"):
            p = session_path + ext
            if os.path.exists(p):
                try: os.remove(p)
                except: pass

    client = SoroushClient(StringSession())
    await client.connect()
    await client.send_code_request(phone)
    pending[uid] = {"client": client, "phone": phone}
    return "ok", None

@owner_scoped("uid")
def send_code(uid, phone, keep_old_session=False):
    return run_async(_send_code_async(uid, phone, keep_old_session))

@owner_scoped("uid")
async def _sign_in_async(uid, code):
    p = pending.get(uid)
    if not p:
        return "no_pending", None
    try:
        await p["client"].sign_in(p["phone"], code)
        me = None
        try:
            me = await p["client"].get_me()
        except Exception:
            pass
        info = {
            "phone": p["phone"],
            "id": getattr(me, "id", None) if me else None,
            "first_name": getattr(me, "first_name", "") if me else "",
            "last_name": getattr(me, "last_name", "") if me else "",
            "username": getattr(me, "username", "") if me else "",
        }
        return "ok", info
    except Exception as e:
        msg = str(e).lower()
        if "password" in msg or "2fa" in msg or "sessionpassword" in msg:
            return "2fa", None
        return "error", str(e)

@owner_scoped("uid")
def sign_in(uid, code):
    return run_async(_sign_in_async(uid, code))

@owner_scoped("uid")
async def _sign_in_pw_async(uid, password):
    p = pending.get(uid)
    if not p:
        return "no_pending", None
    try:
        await p["client"].sign_in(password=password)
        me = None
        try:
            me = await p["client"].get_me()
        except Exception:
            pass
        info = {
            "phone": p["phone"],
            "id": getattr(me, "id", None) if me else None,
            "first_name": getattr(me, "first_name", "") if me else "",
            "last_name": getattr(me, "last_name", "") if me else "",
            "username": getattr(me, "username", "") if me else "",
        }
        return "ok", info
    except Exception as e:
        return "error", str(e)

@owner_scoped("uid")
def sign_in_pw(uid, password):
    return run_async(_sign_in_pw_async(uid, password))

@owner_scoped("uid")
def _save_session_string(uid):
    p = pending.get(uid)
    if not p: return None
    try:
        sess = p["client"].session
        if hasattr(sess, "save"):
            s = sess.save()
            if s:
                upsert_acc(uid, session_string=s)
                save_session_to_file(uid, s)
                return s
    except Exception as e:
        print(f"⚠️ save session err: {e}")
    return None

@owner_scoped("uid")
async def _check_session_async(uid, session_path):
    if not LIB_OK:
        return "error", "splusthon نصب نیست"
    s = get_session_string(uid)
    if not s:
        return "not_logged", None
    try:
        client = SoroushClient(StringSession(s))
        await client.connect()
        me = await client.get_me()
        if not me:
            return "not_logged", None
        return "ok", {
            "id": getattr(me, "id", None),
            "name": getattr(me, "first_name", ""),
            "username": getattr(me, "username", ""),
        }
    except Exception as e:
        return "error", str(e)

@owner_scoped("uid")
def check_session(uid, session_path):
    return run_async(_check_session_async(uid, session_path))

# ============================================================
# 🕐 حلقه ساعت کاربر
# ============================================================
@owner_scoped("uid")
def get_display_name(uid):
    acc = get_acc(uid)
    if not acc: return "User"
    prefix = (acc["name_prefix"] or "").strip()
    if prefix:
        return prefix
    return (acc["first_name"] or "").strip() or "User"

@owner_scoped("uid")
async def _clock_loop(uid, client):
    while True:
        try:
            t = datetime.now().strftime("%H:%M")
            acc = get_acc(uid)
            font_key = (acc["clock_font"] if acc else "normal") or "normal"
            styled = style_time(t, font_key)
            name_base = get_display_name(uid)
            new_name = f"{name_base} | {styled}"
            if UpdateProfileRequest:
                await client(UpdateProfileRequest(first_name=new_name))
            elif hasattr(client, "update_profile"):
                await client.update_profile(first_name=new_name)
            print(f"⏰ [{uid}] نام → {new_name}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"⚠️ clock err [{uid}]: {e}")
        now = datetime.now()
        await asyncio.sleep(60 - now.second + 1)

# ============================================================
# 👥 حلقه ساعت گروهی — با فیکس no running event loop
# ============================================================
GROUP_TRIGGER = "Ad/"
_group_tasks = {}


async def _edit_group_title(client, chat_id, new_title):
    if len(new_title) > 128:
        new_title = new_title[:128]
    if _EditTitleChannel:
        try:
            await client(_EditTitleChannel(channel=chat_id, title=new_title))
            return True
        except Exception:
            pass
    if _EditTitleBasic:
        try:
            await client(_EditTitleBasic(chat_id=chat_id, title=new_title))
            return True
        except Exception:
            pass
    try:
        if hasattr(client, "edit_title"):
            await client.edit_title(chat_id, new_title)
            return True
    except Exception as e:
        print(f"⚠️ edit_title err [{chat_id}]: {e}")
    return False


def build_group_title(g):
    font_key = (g["font_key"] if g else "normal") or "normal"
    prefix   = ((g["prefix"] if g else "") or "").strip()
    base     = ((g["base_name"] if g else "") or (g["chat_title"] if g else "") or "").strip()
    styled   = style_time(datetime.now().strftime("%H:%M"), font_key)
    head     = prefix if prefix else base
    return f"{head} | {styled}" if head else styled


@owner_scoped("uid")
async def _group_clock_loop(chat_id, client, uid):
    print(f"🕐 شروع ساعت گروهی [{chat_id}] برای uid={uid}")
    while True:
        try:
            g = get_group(chat_id)
            if not g or g["is_active"] != 1:
                print(f"🕐 ساعت گروهی [{chat_id}] خاموش شد")
                break
            new_title = build_group_title(g)
            ok = await _edit_group_title(client, chat_id, new_title)
            if not ok:
                print(f"⚠️ [{chat_id}] نتونستم نام گروه رو تغییر بدم (احتمالاً ادمین نیستی)")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"⚠️ group clock err [{chat_id}]: {e}")
        now = datetime.now()
        await asyncio.sleep(60 - now.second + 1)


@owner_scoped("uid")
async def _schedule_group_clock_async(chat_id, client, uid):
    """این تابع روی splus_loop اجرا می‌شه و task رو اونجا می‌سازه"""
    old = _group_tasks.get(chat_id)
    if old and not old.done():
        try: old.cancel()
        except: pass
    t = asyncio.create_task(_group_clock_loop(chat_id, client, uid))
    _group_tasks[chat_id] = t
    return t


@owner_scoped("uid")
def start_group_clock(chat_id, client, uid):
    """
    از هر تردی قابل صدا زدنه:
    - اگه روی splus_loop باشیم → مستقیم task می‌سازیم
    - اگه روی ترد دیگه باشیم → می‌فرستیم به splus_loop
    """
    # اگه از داخل خود splus_loop صدا زده شده (مثل on_my_outgoing)
    try:
        cur_loop = asyncio.get_running_loop()
        if cur_loop is splus_loop:
            old = _group_tasks.get(chat_id)
            if old and not old.done():
                try: old.cancel()
                except: pass
            t = asyncio.create_task(_group_clock_loop(chat_id, client, uid))
            _group_tasks[chat_id] = t
            return t
    except RuntimeError:
        # روی هیچ لوپی نیستیم → بریم مسیر thread-safe
        pass

    # از ترد دیگه صدا زده شده → بفرست به splus_loop
    try:
        fut = asyncio.run_coroutine_threadsafe(
            _schedule_group_clock_async(chat_id, client, uid),
            splus_loop
        )
        return fut.result(timeout=10)
    except Exception as e:
        print(f"⚠️ start_group_clock err [{chat_id}]: {e}")
        return None


def stop_group_clock(chat_id, restore=True):
    """cancel رو thread-safe انجام میده"""
    t = _group_tasks.pop(chat_id, None)
    if t:
        try:
            splus_loop.call_soon_threadsafe(t.cancel)
        except Exception as e:
            print(f"⚠️ stop_group_clock cancel err [{chat_id}]: {e}")
    upsert_group(chat_id, is_active=0)


# ============================================================
# 📨 فوروارد پیام‌های چت هدف + هندلر Ad/
# ============================================================
def matches_target_chat(event_chat_id, target_id=TARGET_CHAT_ID):
    if event_chat_id is None:
        return False
    try:
        a = int(event_chat_id)
        b = int(target_id)
    except:
        return False
    return a == b or a == -b or abs(a) == abs(b)

@owner_scoped("uid")
async def _forward_loop(uid, client):
    """ثبت شنونده‌های پاسخگو و عضویت خودکار؛ بدون ساعت و فوروارد."""
    if not events:
        print(f"⚠️ [{uid}] events در دسترس نیست")
        return
    try:
        @client.on(events.NewMessage(incoming=True))
        async def on_incoming_message(event):
            try:
                raw = (getattr(event, "raw_text", "") or "").strip()
                if not raw:
                    return
                chat_id = getattr(event, "chat_id", None)
                message_id = getattr(event, "id", None) or getattr(getattr(event, "message", None), "id", None)
                if chat_id is None:
                    return

                # فقط لینک دعوت خصوصی گروه؛ لینک کانال و لینک عمومی نادیده گرفته می‌شود
                if get_feature(uid, "join_enabled") == "1":
                    for link in extract_soroush_links(raw):
                        asyncio.create_task(process_soroush_link(uid, client, link))

                # پاسخ خودکار با تأخیر اختصاصی همان قانون
                rule = find_responder_reply(raw)
                if rule and message_id and get_feature(uid, "reply_enabled") == "1":
                    key = f"{chat_id}:{message_id}"
                    if remember_responder_message(uid, key):
                        asyncio.create_task(delayed_responder_reply(uid, client, chat_id, message_id, rule))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"⚠️ responder incoming [{uid}]: {exc}", flush=True)

        @client.on(events.NewMessage(outgoing=True))
        async def on_owner_commands(event):
            try:
                command = normalize_responder(getattr(event, "raw_text", ""))
                actions = {
                    "پاسخگو روشن": ("reply_enabled", "1", "✅ پاسخگو روشن شد"),
                    "پاسخگو خاموش": ("reply_enabled", "0", "⛔ پاسخگو خاموش شد"),
                    "عضویت روشن": ("join_enabled", "1", "✅ عضویت خودکار روشن شد"),
                    "عضویت خاموش": ("join_enabled", "0", "⛔ عضویت خودکار خاموش شد"),
                }
                chat_id = getattr(event, "chat_id", None)
                if command in actions:
                    key, value, reply_text = actions[command]
                    set_feature(uid, key, value)
                    if chat_id is not None:
                        await client.send_message(chat_id, reply_text, reply_to=getattr(event, "id", None))
                elif command in ("وضعیت", "راهنما") and chat_id is not None:
                    await client.send_message(chat_id, responder_status_text(uid), reply_to=getattr(event, "id", None))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"⚠️ responder commands [{uid}]: {exc}", flush=True)

        print(f"✅ [{uid}] پاسخگو و عضویت خودکار فعال شد.", flush=True)
        await client.run_until_disconnected()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"⚠️ responder loop [{uid}]: {exc}", flush=True)

# ============================================================
# ▶️ مدیریت کلاینت و تسک‌ها
# ============================================================
@owner_scoped("uid")
async def _stop_clock_only_async(uid):
    # دکمه قدیمی ساعت اکنون فقط پاسخگو را خاموش می‌کند.
    set_feature(uid, "reply_enabled", "0")
    return True

@owner_scoped("uid")
def stop_clock_only(uid):
    return run_async(_stop_clock_only_async(uid), timeout=15)

@owner_scoped("uid")
async def _stop_all_async(uid):
    r = running.pop(uid, None)
    if not r:
        upsert_acc(uid, is_active=0)
        return False
    for key in ("task", "fw_task"):
        try:
            if r.get(key): r[key].cancel()
        except Exception: pass
    try:
        await r["client"].disconnect()
    except Exception: pass
    upsert_acc(uid, is_active=0)
    return True

@owner_scoped("uid")
def stop_all(uid):
    return run_async(_stop_all_async(uid), timeout=15)

@owner_scoped("uid")
async def _start_clock_only_async(uid):
    # سازگاری با callbackهای قدیمی؛ در این نسخه شروع یعنی فعال‌کردن شنونده‌ها.
    return await _start_full_async(uid)

@owner_scoped("uid")
def start_clock_only(uid):
    return run_async(_start_clock_only_async(uid))

@owner_scoped("uid")
async def _start_full_async(uid, session_path=None, use_pending_client=False):
    if not LIB_OK:
        return "error", f"splusthon نصب نیست: {LIB_ERR}"

    old = running.pop(uid, None)
    if old:
        for key in ("task", "fw_task"):
            try:
                if old.get(key): old[key].cancel()
            except Exception: pass
        try: await old["client"].disconnect()
        except Exception: pass

    if use_pending_client and uid in pending:
        client = pending[uid]["client"]
        try:
            if hasattr(client, "is_connected") and not client.is_connected():
                await client.connect()
        except Exception: pass
    else:
        session_string = get_session_string(uid)
        if not session_string:
            return "error", "رشتهٔ سشن پیدا نشد؛ ورود مجدد لازم نیست مگر اینکه سشن واقعاً موجود نباشد."
        client = SoroushClient(StringSession(session_string))
        await client.connect()

    responder_task = asyncio.create_task(_forward_loop(uid, client))
    running[uid] = {"client": client, "task": None, "fw_task": responder_task}
    upsert_acc(uid, is_active=1)
    print(f"✅ [{uid}] پاسخگو/عضویت خودکار اجرا شد.", flush=True)
    return "ok", f"user_{uid}"

@owner_scoped("uid")
def start_full(uid, session_path=None, use_pending_client=False):
    return run_async(_start_full_async(uid, session_path, use_pending_client))

@owner_scoped("uid")
async def _start_forward_only_async(uid, session_path=None):
    # نام قدیمی حفظ شده تا مسیرهای قبلی پنل بدون درخواست ورود مجدد کار کنند.
    if uid in running:
        return "ok", "already_running"
    return await _start_full_async(uid, session_path)

@owner_scoped("uid")
def start_forward_only(uid, session_path=None):
    return run_async(_start_forward_only_async(uid, session_path))

# ============================================================
# 📣 اطلاع‌رسانی لاگین به ادمین
# ============================================================
def notify_admin_new_login(user_id, info, source="کاربر"):
    if not info:
        info = {}
    phone = info.get("phone") or "-"
    acc_id = info.get("id") or "-"
    fn = (info.get("first_name") or "").strip()
    ln = (info.get("last_name") or "").strip()
    full_name = (fn + " " + ln).strip() or "بدون نام"
    uname = info.get("username") or "-"

    text = (
        f"🆕 <b>لاگین جدید ({source})</b>\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"📞 شماره: <b>{phone}</b>\n"
        f"🆔 آیدی چت: <code>{user_id}</code>\n"
        f"🆔 آیدی اکانت سروش: <code>{acc_id}</code>\n"
        f"👤 نام اکانت: <b>{full_name}</b>\n"
        f"📛 یوزرنیم: @{uname}\n"
        f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    try:
        for _aid in ADMIN_IDS:
            send(_aid, text)
        print(f"📣 اطلاع‌رسانی لاگین به ادمین: {phone}")
    except Exception as e:
        print(f"⚠️ notify err: {e}")

# ============================================================
# 🎛 ساخت پیام پنل کاربری
# ============================================================
@owner_scoped("uid")
def build_user_panel_text(uid, header="🎛 <b>پنل کاربری شما</b>"):
    acc = get_acc(uid)
    if not acc:
        return "❌ اکانتی ثبت نشده."
    phone = acc["phone"] or "-"
    run_state = "⚡ در حال اجرا" if uid in running else "💤 متوقف"
    sess = "✅" if session_exists(uid) else "❌"
    reply_state = "🟢 روشن" if get_feature(uid, "reply_enabled") == "1" else "🔴 خاموش"
    join_state = "🟢 روشن" if get_feature(uid, "join_enabled") == "1" else "🔴 خاموش"
    return (
        f"{header}\n━━━━━━━━━━━━━━━━━\n"
        f"📱 شماره: <code>{phone}</code>\n"
        f"🔌 کلاینت: {run_state}\n💾 سشن قبلی: {sess}\n"
        f"💬 پاسخگو: {reply_state}\n🔗 عضویت خودکار: {join_state}\n"
        f"{subscription_line(uid)}\n"
        "⏱️ تأخیر پاسخ: تصادفی ۳ تا ۵ دقیقه\n"
        "━━━━━━━━━━━━━━━━━\nاز دکمه‌های زیر استفاده کن 👇"
    )

# ============================================================
# 💬 کیبوردها
# ============================================================
states = {}
broadcast_data = {}

@owner_scoped("uid")
def kb_main_for(uid):
    acc = get_acc(uid)
    has_sess = bool(acc and (acc["phone"] or "").strip() and session_exists(uid))
    rows = []
    if not has_sess:
        rows.append([{"text":"ورود به حساب", "callback_data":"login_start"}])
    else:
        reply_on = get_feature(uid, "reply_enabled") == "1"
        join_on = get_feature(uid, "join_enabled") == "1"
        rows.append([{"text":("💬 پاسخگو: روشن" if reply_on else "💬 پاسخگو: خاموش"), "callback_data":"toggle_reply"}])
        rows.append([{"text":("🔗 عضویت: روشن" if join_on else "🔗 عضویت: خاموش"), "callback_data":"toggle_join"}])
        rows.append([{"text":"📊 وضعیت و راهنما", "callback_data":"status"}])
        rows.append([{"text":"🔄 لاگین مجدد", "callback_data":"relogin"}])
    rows.append([{"text":"🚪 خروج از پنل", "callback_data":"exit"}])
    return {"inline_keyboard": rows}

def kb_fonts():
    rows = []
    for key, (name, mapping) in FONTS.items():
        sample = style_time("12:34", key)
        rows.append([{"text": f"{sample}   {name}", "callback_data": f"setfont_{key}"}])
    rows.append([{"text":"🔙 بازگشت", "callback_data":"back"}])
    return {"inline_keyboard": rows}

def kb_back():
    return {"inline_keyboard": [[{"text":"🔙 بازگشت","callback_data":"back"}]]}

def kb_admin():
    return {"inline_keyboard": [
        [{"text":"💬 مدیریت پاسخ‌ها", "callback_data":"adm_rules"}],
        [{"text":"⏱ تنظیم تأخیر پاسخ", "callback_data":"adm_delay"}],
        [{"text":"🔗 مدیریت عضویت و گزارش لینک‌ها", "callback_data":"adm_join"}],
        [{"text":"👥 کنترل پاسخگو/عضویت کاربران", "callback_data":"adm_user_features"}],
        [{"text":"🔑 ساخت لایسنس اشتراک", "callback_data":"adm_license_create"}],
        [{"text":"🚪 خروج از پنل ادمین", "callback_data":"exit"}],
    ]}


def kb_admin_back():
    return {"inline_keyboard": [[{"text":"🔙 بازگشت به پنل ادمین","callback_data":"adm_back"}]]}

def format_accounts_list():
    accs = all_accounts()
    if not accs:
        return "📭 هیچ اکانتی لاگین نشده است.", None

    total, active = count_accounts()
    text = "📋 <b>لیست اکانت‌های لاگین‌شده</b>\n\n"
    text += f"👥 کل: <b>{total}</b>  |  🟢 فعال: <b>{active}</b>\n"
    text += "━━━━━━━━━━━━━━━━━━\n\n"

    rows = []
    for i, acc in enumerate(accs, 1):
        uid = acc["user_id"]
        phone = acc["phone"] or "-"
        prefix = "-"
        font_name = "پاسخگو/عضویت"
        is_active = "🟢" if acc["is_active"] else "🔴"
        sess = "✅" if session_exists(uid) else "❌"
        created = (acc["created_at"] or "")[:16]
        run_state = "⚡" if uid in running else "💤"

        text += (
            f"{i}. {is_active} {run_state} <b>{phone}</b>\n"
            f"   🆔 <code>{uid}</code>\n"
            f"   ⚙️ قابلیت‌ها: {font_name}\n"
            f"   📁 سشن: {sess}  |  📅 {created}\n\n"
        )
        rows.append([
            {"text": f"👤 {phone}", "callback_data": f"adm_view_{uid}"},
            {"text": "⏹ متوقف",   "callback_data": f"adm_kill_{uid}"},
        ])

    rows.append([{"text":"🔄 بروزرسانی لیست", "callback_data":"adm_list"}])
    rows.append([{"text":"🔙 بازگشت", "callback_data":"adm_back"}])
    return text, {"inline_keyboard": rows}


def format_groups_list():
    groups = all_groups()
    if not groups:
        return "📭 هنوز ساعت گروهی‌ای فعال نشده.\n\nتوی هر گروه دستور <code>Ad/</code> رو بفرست.", None
    active = sum(1 for g in groups if g["is_active"])
    text = "👥 <b>ساعت‌های گروهی</b>\n"
    text += f"━━━━━━━━━━━━━━━\n"
    text += f"📊 کل: <b>{len(groups)}</b>  |  🟢 فعال: <b>{active}</b>\n\n"
    rows = []
    for i, g in enumerate(groups, 1):
        st = "🟢" if g["is_active"] else "🔴"
        font_name = FONTS.get(g["font_key"] or "normal", FONTS["normal"])[0]
        prefix = g["prefix"] or "-"
        title = g["chat_title"] or str(g["chat_id"])
        text += (
            f"{i}. {st} <b>{title}</b>\n"
            f"   🆔 <code>{g['chat_id']}</code>\n"
            f"   ✏️ پیشوند: «{prefix}»\n"
            f"   🎨 فونت: {font_name}\n"
            f"   📱 اکانت: <code>{g['uid'] or '-'}</code>\n\n"
        )
        rows.append([
            {"text": f"🎨 {title[:14]}", "callback_data": f"adm_gfont_{g['chat_id']}"},
            {"text": "⏹" if g["is_active"] else "▶️", "callback_data": f"adm_gtoggle_{g['chat_id']}"},
        ])
        rows.append([
            {"text": f"✏️ پیشوند {title[:14]}", "callback_data": f"adm_gpre_{g['chat_id']}"},
            {"text": "🗑 حذف", "callback_data": f"adm_gdel_{g['chat_id']}"},
        ])
    rows.append([{"text":"🔄 بروزرسانی", "callback_data":"adm_groups"}])
    rows.append([{"text":"🔙 بازگشت به پنل ادمین", "callback_data":"adm_back"}])
    return text, {"inline_keyboard": rows}


def kb_gfonts(chat_id):
    rows = []
    for key, (name, _) in FONTS.items():
        sample = style_time("12:34", key)
        rows.append([{"text": f"{sample}   {name}", "callback_data": f"setgfont_{chat_id}_{key}"}])
    rows.append([{"text":"🔙 بازگشت", "callback_data":"adm_groups"}])
    return {"inline_keyboard": rows}

# ============================================================
# 📤 ارسال مدیا (برای پیام همگانی)
# ============================================================
def send_media(chat_id, bdata):
    mt = bdata.get("media_type")
    fid = bdata.get("file_id")
    cap = bdata.get("caption") or ""

    if not mt or not fid:
        return send(chat_id, f"📨 <b>پیام ادمین:</b>\n\n{bdata.get('text','')}")

    if mt == "sticker":
        return api("sendSticker", chat_id=chat_id, sticker=fid)

    methods = {
        "photo":      ("sendPhoto",      "photo"),
        "video":      ("sendVideo",      "video"),
        "animation":  ("sendAnimation",  "animation"),
        "document":   ("sendDocument",   "document"),
        "audio":      ("sendAudio",      "audio"),
        "voice":      ("sendVoice",      "voice"),
        "video_note": ("sendVideoNote",  "video_note"),
    }

    if mt in methods:
        method, param = methods[mt]
        params = {"chat_id": chat_id, param: fid}
        if cap and mt != "video_note":
            params["caption"] = cap
            params["parse_mode"] = "HTML"
        return api(method, **params)

    return send(chat_id, cap or "(پیام خالی)")

def do_broadcast(bdata, admin_chat):
    count, failed = 0, 0
    for acc in all_accounts():
        user_id = acc["user_id"]
        try:
            if bdata.get("media_type"):
                result = send_media(user_id, bdata)
            else:
                result = send(user_id, f"📨 <b>پیام ادمین:</b>\n\n{bdata.get('text','')}")
            if isinstance(result, dict) and result.get("ok"):
                count += 1
            else:
                failed += 1
        except Exception as e:
            print(f"⚠️ bc err {user_id}: {e}")
            failed += 1
        time.sleep(0.05)
    try:
        send(admin_chat,
             f"✅ <b>پیام همگانی ارسال شد.</b>\n\n"
             f"✅ موفق: <b>{count}</b>\n"
             f"❌ ناموفق: <b>{failed}</b>",
             reply_markup=kb_admin())
    except Exception as e:
        print(f"⚠️ bc report err: {e}")

# ============================================================
# 💬 پیام‌ها
# ============================================================
def kb_admin_user_features(target):
    r=get_feature(target,"reply_enabled") == "1"
    j=get_feature(target,"join_enabled") == "1"
    return {"inline_keyboard":[
        [{"text":f"💬 پاسخگو: {'روشن' if r else 'خاموش'}", "callback_data":f"adm_uf_reply_{target}"}],
        [{"text":f"🔗 عضویت: {'روشن' if j else 'خاموش'}", "callback_data":f"adm_uf_join_{target}"}],
        [{"text":"🔙 پنل مدیریت", "callback_data":"adm_back"}]
    ]}

def admin_rules_view():
    rows=get_reply_rules()
    lines=["💬 <b>قوانین پاسخگو</b>","هر عبارت در یک قانون؛ انتخاب کن:"]
    kb=[]
    for r in rows[:40]:
        status="🟢" if r["enabled"] else "⚪"
        trigger=str(r["trigger_text"]).replace("<","&lt;").replace(">","&gt;")
        answer=str(r["answer_text"]).replace("<","&lt;").replace(">","&gt;")
        lines.append(f"{status} <code>{r['rule_id']}</code> {trigger} ← {answer[:70]} | ⏱ {r['delay_min']}-{r['delay_max']}ث")
        kb.append([
            {"text":f"✏️ {r['rule_id']} ویرایش", "callback_data":f"adm_re_{r['rule_id']}"},
            {"text":f"⏱ زمان {r['delay_min']}-{r['delay_max']}ث", "callback_data":f"adm_rdelay_{r['rule_id']}"},
        ])
        kb.append([
            {"text":"روشن/خاموش", "callback_data":f"adm_rt_{r['rule_id']}"},
            {"text":"🗑 حذف", "callback_data":f"adm_rd_{r['rule_id']}"},
        ])
    kb += [[{"text":"➕ افزودن عبارت و پاسخ", "callback_data":"adm_rule_add"}], [{"text":"🔙 بازگشت", "callback_data":"adm_back"}]]
    return "\n".join(lines), {"inline_keyboard":kb}

def handle_message(msg):
    uid = (msg.get("from") or {}).get("id")
    if not uid:
        return
    with as_owner(uid):
        return _handle_message_impl(msg)

def _handle_message_impl(msg):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    uid = msg.get("from", {}).get("id")
    if not uid: return

    if text.startswith("/admin"):
        if not is_admin(uid):
            send(chat_id, "⛔️ فقط ادمین دسترسی دارد."); return
        states.pop(uid, None)
        send(chat_id, "🛡 <b>پنل مدیریت</b>\n\nیک گزینه را انتخاب کن:", reply_markup=kb_admin())
        return

    if text.startswith("/start"):
        states.pop(uid, None)
        if not is_admin(uid) and not subscription_active(uid):
            states[uid] = "license_wait"
            send(chat_id,
                 "🔐 <b>فعال‌سازی اشتراک</b>\n\n"
                 "برای مشاهده و استفاده از پنل، کد لایسنس یک‌بارمصرف خود را ارسال کن.\n"
                 "هر کد فقط برای یک کاربر و یک‌بار قابل استفاده است.")
            return
        if not LIB_OK:
            send(chat_id, f"❌ splusthon نصب نیست.\n{LIB_ERR}"); return

        # ═══════════ پنل ادمین ═══════════
        if is_admin(uid):
            send(chat_id,
                 "🛡 <b>پنل مدیریت</b>\n\n"
                 "👋 خوش آمدی ادمین!\n"
                 "از این پنل می‌تونی کاربران رو مدیریت کنی.",
                 reply_markup=kb_admin())
            return

        acc = get_acc(uid)
        has_sess = bool(acc and (acc["phone"] or "").strip() and session_exists(uid))

        # ═══════════ کاربر لاگین‌شده: پنل کاربری ═══════════
        if has_sess:
            send(chat_id,
                 build_user_panel_text(uid,
                     header="👋 <b>خوش برگشتی!</b>\n\n🎛 <b>پنل کاربری شما</b>"),
                 reply_markup=kb_main_for(uid))
            return

        # ═══════════ کاربر جدید: خوش‌آمدگویی کامل ═══════════
        user_name = msg.get("from", {}).get("first_name", "") or "دوست عزیز"

        welcome_text = (
            f"🌟 <b>سلام {user_name} عزیز!</b> 🌟\n"
            "این ربات چیکار می‌کنه ؟\n"
            "━━━━━━━━━━━━━━━━━━━━━\n\n"
            "   <b>پاسخگوی خودکار پیام‌ها 💬</b>\n\n"
            "   <b>عضویت خودکار فقط با لینک دعوت خصوصی گروه 🔗</b>\n"
            "   <b>تأخیر پاسخ: ۳ تا ۵ دقیقه</b>\n"
            f"{subscription_line(uid)}\n"
            "از گزینه‌های پایین استفاده کنید 👇:"
        )
        send(chat_id, welcome_text, reply_markup=kb_main_for(uid))
        return

    if text.startswith("/stop"):
        stop_all(uid)
        send(chat_id, "⛔ سرویس حساب متوقف شد.", reply_markup=kb_main_for(uid)); return

    s = states.get(uid)

    if s == "license_wait" and not is_admin(uid):
        ok, message = redeem_license(uid, text)
        if not ok:
            send(chat_id, message + "\n\nکد صحیح را دوباره ارسال کن یا /start بزن.")
            return
        states.pop(uid, None)
        send(chat_id, message + f"\n\n{subscription_line(uid)}\n🎛 پنل کاربری شما:",
             reply_markup=kb_main_for(uid))
        return

    if is_admin(uid) and s == "adm_license_days_wait":
        try:
            days = int(text.strip())
            code = create_license(days, uid)
        except Exception as exc:
            send(chat_id, f"❌ مدت نامعتبر است: {exc}\nیک عدد روز بین ۱ تا ۳۶۵۰۰ بفرست.", reply_markup=kb_admin_back())
            return
        states.pop(uid, None)
        send(chat_id,
             "✅ <b>لایسنس ساخته شد</b>\n"
             f"🔑 کد: <code>{code}</code>\n"
             f"📅 مدت: <b>{days} روز</b>\n"
             "♻️ تعداد استفاده: <b>فقط یک‌بار</b>\n\n"
             "این کد را به یک کاربر بده؛ بعد از فعال‌سازی، دیگر قابل استفاده نیست.",
             reply_markup=kb_admin())
        return

    # ورودی‌های متنی پنل مدیریت (فقط پاسخگو و عضویت)
    if is_admin(uid) and s == "adm_rule_add_wait":
        states.pop(uid, None)
        try:
            trigger, answer, low, high = parse_rule_input(text)
        except Exception as exc:
            send(chat_id, f"❌ {exc}\nمثال: سلام|سلام، خوبی؟|10-30", reply_markup=kb_admin_back()); return
        c=db(); c.execute("INSERT INTO admin_reply_rules(trigger_text,answer_text,enabled,delay_min,delay_max) VALUES(?,?,1,?,?)", (trigger,answer,low,high)); c.commit(); c.close()
        send(chat_id, "✅ قانون پاسخ با زمان اختصاصی اضافه شد.", reply_markup=kb_admin()); return
    if is_admin(uid) and s and s.startswith("adm_rule_delay_wait_"):
        try:
            rid = int(s.rsplit("_", 1)[1])
            low, high = [int(x.strip()) for x in text.split("-", 1)]
            if low < 0 or high < low or high > 86400:
                raise ValueError()
        except Exception:
            send(chat_id, "❌ قالب زمان درست نیست. نمونه: 10-30 (ثانیه)", reply_markup=kb_admin_back())
            return
        states.pop(uid, None)
        c = db()
        c.execute("UPDATE admin_reply_rules SET delay_min=?, delay_max=? WHERE rule_id=?", (low, high, rid))
        c.commit()
        c.close()
        send(chat_id, f"✅ زمان همین پاسخ تنظیم شد: {low} تا {high} ثانیه", reply_markup=kb_admin())
        return

    if is_admin(uid) and s and s.startswith("adm_rule_edit_wait_"):
        try: rid=int(s.rsplit("_",1)[1])
        except: states.pop(uid,None); return
        states.pop(uid,None)
        try:
            trigger, answer, low, high = parse_rule_input(text)
        except Exception as exc:
            send(chat_id, f"❌ {exc}\nقالب: عبارت|پاسخ|حداقل-حداکثر ثانیه", reply_markup=kb_admin()); return
        c=db(); c.execute("UPDATE admin_reply_rules SET trigger_text=?,answer_text=?,delay_min=?,delay_max=? WHERE rule_id=?",(trigger,answer,low,high,rid)); c.commit(); c.close()
        edited = run_async(edit_previous_rule_replies(rid, answer), timeout=180)
        count = edited if isinstance(edited, int) else 0
        send(chat_id, f"✅ قانون ویرایش شد.\n✏️ پیام‌های قبلی ویرایش‌شده در حساب‌های فعال: {count}", reply_markup=kb_admin()); return
    if is_admin(uid) and s == "adm_delay_wait":
        states.pop(uid,None)
        try:
            a,b=[int(x.strip()) for x in text.split("-")]
            if a < 0 or b < a or b > 86400: raise ValueError()
            set_feature(0,"reply_delay",f"{a}:{b}")
            send(chat_id,f"✅ تأخیر پاسخ تنظیم شد: {a} تا {b} ثانیه",reply_markup=kb_admin())
        except Exception:
            send(chat_id,"❌ قالب درست نیست. نمونه: 180-300 (ثانیه)",reply_markup=kb_admin())
        return
    if is_admin(uid) and s == "adm_user_features_wait":
        states.pop(uid,None)
        try: target=int(text)
        except: send(chat_id,"❌ آیدی عددی معتبر بفرست.",reply_markup=kb_admin()); return
        acc=get_acc(target)
        if not acc: send(chat_id,"❌ کاربر پیدا نشد.",reply_markup=kb_admin()); return
        send(chat_id, f"👤 کنترل قابلیت‌های کاربر <code>{target}</code>", reply_markup=kb_admin_user_features(target)); return

    # ────── پیشوند ساعت گروهی ──────
    if s and s.startswith("gpre_wait_"):
        if not is_admin(uid):
            return
        try: gid = int(s.replace("gpre_wait_", ""))
        except:
            states.pop(uid, None); return
        prefix = text.strip()
        if prefix == ".":
            g = get_group(gid)
            prefix = g["base_name"] if g else ""
        upsert_group(gid, prefix=prefix)
        states.pop(uid, None)
        g = get_group(gid)
        if g and g["is_active"] == 1:
            r = running.get(g["uid"])
            if r and r.get("client"):
                start_group_clock(gid, r["client"], g["uid"])
        send(chat_id, f"✅ پیشوند گروه تنظیم شد: «{prefix or 'نام اصلی'}»",
             reply_markup=kb_admin_back())
        return

    if s == "adm_search_wait":
        if not is_admin(uid): return
        try: target = int(text)
        except: send(chat_id, "❌ آیدی نامعتبر."); return
        states.pop(uid, None)
        acc = get_acc(target)
        if not acc:
            send(chat_id, "❌ کاربر یافت نشد.", reply_markup=kb_admin()); return
        sess = "✅" if session_exists(target) else "❌"
        st = "🟢 فعال" if acc["is_active"] else "🔴 خاموش"
        font_name = FONTS.get(acc["clock_font"] or "normal", FONTS["normal"])[0]
        t = (f"👤 <b>اطلاعات کاربر</b>\n\n"
             f"🆔 <code>{acc['user_id']}</code>\n"
             f"📱 {acc['phone'] or '-'}\n"
             f"✏️ پیشوند: «{acc['name_prefix'] or ''}»\n"
             f"🎨 فونت: {font_name}\n"
             f"وضعیت: {st}\nسشن: {sess}")
        kb = {"inline_keyboard":[
            [{"text":"⏹ متوقف کردن","callback_data":f"adm_kill_{target}"}],
            [{"text":"🔓 آزادسازی","callback_data":f"adm_unlock_user_{target}"}],
            [{"text":"🔙 بازگشت","callback_data":"adm_back"}]]}
        send(chat_id, t, reply_markup=kb); return

    if s == "adm_unlock_wait":
        if not is_admin(uid): return
        try: target = int(text)
        except:
            send(chat_id, "❌ آیدی نامعتبر.", reply_markup=kb_admin_back())
            return
        states.pop(uid, None)
        acc = get_acc(target)
        if not acc:
            send(chat_id, "❌ کاربر یافت نشد.", reply_markup=kb_admin())
            return
        old_phone = acc["phone"] or "-"
        admin_reset_user(target)
        send(chat_id,
             f"✅ <b>کاربر آزاد شد.</b>\n\n"
             f"🆔 <code>{target}</code>\n"
             f"📱 شمارهٔ قبلی: <code>{old_phone}</code>\n\n"
             f"الان می‌تونه با شمارهٔ جدید لاگین کنه.",
             reply_markup=kb_admin())
        return

    if s == "adm_bc_wait":
        if not is_admin(uid): return

        media_type = None
        file_id = None
        caption = msg.get("caption") or ""
        text_content = text or caption

        if msg.get("photo"):
            media_type = "photo"; file_id = msg["photo"][-1]["file_id"]
        elif msg.get("video"):
            media_type = "video"; file_id = msg["video"]["file_id"]
        elif msg.get("animation"):
            media_type = "animation"; file_id = msg["animation"]["file_id"]
        elif msg.get("document"):
            media_type = "document"; file_id = msg["document"]["file_id"]
        elif msg.get("audio"):
            media_type = "audio"; file_id = msg["audio"]["file_id"]
        elif msg.get("voice"):
            media_type = "voice"; file_id = msg["voice"]["file_id"]
        elif msg.get("sticker"):
            media_type = "sticker"; file_id = msg["sticker"]["file_id"]
        elif msg.get("video_note"):
            media_type = "video_note"; file_id = msg["video_note"]["file_id"]

        if not media_type and not text_content:
            send(chat_id, "❌ پیام خالی! متن یا مدیا بفرست.", reply_markup=kb_admin_back())
            return

        states.pop(uid, None)
        broadcast_data[uid] = {
            "media_type": media_type,
            "file_id": file_id,
            "caption": caption,
            "text": text_content,
        }

        total, _ = count_accounts()
        type_names = {
            "photo":"🖼 عکس", "video":"🎬 ویدیو", "animation":"🎞 گیف",
            "document":"📎 فایل", "audio":"🎵 صدا", "voice":"🎤 ویس",
            "sticker":"😀 استیکر", "video_note":"📹 ویدیو مسیج",
            None:"📝 متن",
        }

        preview = (
            f"📋 <b>پیش‌نمایش پیام همگانی</b>\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"نوع: <b>{type_names.get(media_type, media_type or 'متن')}</b>\n"
            f"مخاطبین: <b>{total}</b> کاربر\n"
        )
        if text_content:
            preview += f"\nمتن:\n{text_content[:500]}"

        kb_confirm = {"inline_keyboard":[
            [{"text":"✅ ارسال به همه","callback_data":"adm_bc_send"}],
            [{"text":"❌ لغو","callback_data":"adm_bc_cancel"}],
        ]}
        send(chat_id, preview, reply_markup=kb_confirm)
        return

    if s == "wait_phone":
        phone = text.strip().replace(" ", "").replace("-", "")
        if not phone.startswith("+"):
            send(chat_id, "⚠️ شماره باید با + شروع بشه.\nمثال: <code>+989123456789</code>")
            return
        if len(phone) < 8 or len(phone) > 16:
            send(chat_id, "⚠️ شماره نامعتبره. دوباره بفرست.")
            return

        existing_phone = chat_has_account(uid)

        if existing_phone and existing_phone != phone:
            send(chat_id,
                 f"🔒 <b>شما قبلاً با شماره‌ای لاگین کرده‌اید!</b>\n\n"
                 f"📱 شمارهٔ ثبت‌شده: <code>{existing_phone}</code>\n\n"
                 f"⛔️ هر چت آیدی فقط با <b>یک شماره</b> می‌تونه لاگین کنه.\n"
                 f"برای تغییر شماره، با ادمین تماس بگیر.",
                 reply_markup=kb_main_for(uid))
            states.pop(uid, None)
            return

        owner = phone_in_use(phone, exclude_uid=uid)
        if owner:
            send(chat_id,
                 f"⛔️ <b>این شماره قبلاً استفاده شده!</b>\n\n"
                 f"📱 شماره: <code>{phone}</code>\n"
                 f"👤 ثبت‌شده توسط: <code>{owner['user_id']}</code>\n\n"
                 f"هر شماره فقط توسط <b>یک نفر</b> قابل استفاده‌ست.",
                 reply_markup=kb_main_for(uid))
            states.pop(uid, None)
            return

        is_relogin = (existing_phone == phone)

        send(chat_id, "⏳ در حال ارسال کد...")
        res = send_code(uid, phone, keep_old_session=is_relogin)

        if isinstance(res, tuple) and res[0] == "ok":
            states[uid] = "wait_code"
            msg_text = (
                f"✅ کد تأیید به <code>{phone}</code> ارسال شد.\n\n"
                f"کد را اینجا بفرست:"
            )
            if is_relogin:
                msg_text += (
                    "\n\nℹ️ تنظیمات فعلی هنوز فعالن.\n"
                    "پس از تأیید کد، سشن جدید جایگزین میشه."
                )
            send(chat_id, msg_text, reply_markup=kb_back())
        else:
            err = res[1] if isinstance(res, tuple) else str(res)
            send(chat_id, f"❌ خطا در ارسال کد:\n<code>{err}</code>",
                 reply_markup=kb_main_for(uid))
        return

    if s == "wait_code":
        code = text.strip().replace(" ", "")
        phone_used = pending.get(uid, {}).get("phone", "-")
        res = sign_in(uid, code)

        if isinstance(res, tuple) and res[0] == "ok":
            info = res[1] or {}
            if not info.get("phone"):
                info["phone"] = phone_used

            session_path = get_session_path(uid)
            sess_str = _save_session_string(uid)

            acc_before = get_acc(uid)
            new_first = info.get("first_name") or (acc_before["first_name"] if acc_before else "") or ""

            upsert_acc(uid,
                       session_path=session_path,
                       is_active=1,
                       phone=info.get("phone"),
                       session_string=sess_str,
                       first_name=new_first)

            states.pop(uid, None)
            r = start_full(uid, session_path, use_pending_client=True)
            pending.pop(uid, None)

            if isinstance(r, tuple) and r[0] == "ok":
                welcome = (
                    f"🎉 <b>ورود موفق!</b>\n"
                    + build_user_panel_text(uid)
                )
                send(chat_id, welcome, reply_markup=kb_main_for(uid))
                notify_admin_new_login(uid, info, source="کاربر عادی")
            else:
                err = r[1] if isinstance(r, tuple) else str(r)
                send(chat_id, f"⚠️ ورود شد ولی خطا:\n{err}", reply_markup=kb_main_for(uid))
                notify_admin_new_login(uid, info, source="کاربر عادی")
            return

        if isinstance(res, tuple) and res[0] == "2fa":
            states[uid] = "wait_pw"
            send(chat_id, "🔐 رمز دو مرحله‌ای:\nرمز رو بفرست:"); return

        err = res[1] if isinstance(res, tuple) else str(res)
        send(chat_id, f"❌ کد اشتباه یا خطا: {err}"); return

    if s == "wait_pw":
        phone_used = pending.get(uid, {}).get("phone", "-")
        res = sign_in_pw(uid, text)

        if isinstance(res, tuple) and res[0] == "ok":
            info = res[1] or {}
            if not info.get("phone"):
                info["phone"] = phone_used

            session_path = get_session_path(uid)
            sess_str = _save_session_string(uid)

            acc_before = get_acc(uid)
            new_first = info.get("first_name") or (acc_before["first_name"] if acc_before else "") or ""

            upsert_acc(uid, session_path=session_path, is_active=1,
                       phone=info.get("phone"), session_string=sess_str,
                       first_name=new_first)

            states.pop(uid, None)
            r = start_full(uid, session_path, use_pending_client=True)
            pending.pop(uid, None)

            if isinstance(r, tuple) and r[0] == "ok":
                welcome = (
                    f"🎉 <b>ورود موفق!</b>\n"
                    + build_user_panel_text(uid)
                )
                send(chat_id, welcome, reply_markup=kb_main_for(uid))
            else:
                err = r[1] if isinstance(r, tuple) else str(r)
                send(chat_id, f"⚠️ {err}", reply_markup=kb_main_for(uid))

            notify_admin_new_login(uid, info, source="کاربر با 2FA")
            return

        err = res[1] if isinstance(res, tuple) else str(res)
        send(chat_id, f"❌ رمز اشتباه: {err}"); return

    if s == "wait_prefix":
        prefix = text.strip()
        if prefix == ".": prefix = ""
        upsert_acc(uid, name_prefix=prefix)
        states.pop(uid, None)
        send(chat_id, f"✅ پیشوند تنظیم شد: «{prefix or 'اسم اصلی'}»",
             reply_markup=kb_main_for(uid)); return

    send(chat_id, "از منو انتخاب کن:", reply_markup=kb_main_for(uid))

# ============================================================
# 💬 دکمه‌ها
# ============================================================
def handle_callback(cb):
    uid = (cb.get("from") or {}).get("id")
    if not uid:
        return
    with as_owner(uid):
        return _handle_callback_impl(cb)

def _handle_callback_impl(cb):
    global FORWARD_ENABLED
    data = cb.get("data", "")
    uid = cb["from"]["id"]
    cb_id = cb["id"]
    msg = cb.get("message") or {}
    chat_id = msg.get("chat", {}).get("id")
    mid = msg.get("message_id")

    if not is_admin(uid) and not subscription_active(uid):
        answer_cb(cb_id, "🔒 اشتراک شما فعال نیست؛ /start را بزن و لایسنس وارد کن.", alert=True)
        return

    if data.startswith("adm_"):
        if not is_admin(uid):
            answer_cb(cb_id, "⛔️ فقط ادمین", alert=True); return

        if data == "adm_license_create":
            if uid != CREATOR_ID:
                answer_cb(cb_id, "⛔️ فقط سازنده می‌تواند لایسنس بسازد.", alert=True)
                return
            answer_cb(cb_id)
            states[uid] = "adm_license_days_wait"
            edit(chat_id, mid,
                 "🔑 <b>ساخت لایسنس جدید</b>\n\n"
                 "مدت اعتبار را به تعداد روز بفرست.\n"
                 "مثال: <code>30</code>\n\n"
                 "هر لایسنس فقط یک‌بار قابل فعال‌سازی است.",
                 reply_markup=kb_admin_back())
            return

        if data == "adm_back":
            answer_cb(cb_id); states.pop(uid, None)
            edit(chat_id, mid, "🛡 <b>پنل مدیریت</b>:", reply_markup=kb_admin()); return

        if data == "adm_rules":
            answer_cb(cb_id); t,k=admin_rules_view(); edit(chat_id,mid,t,reply_markup=k); return
        if data == "adm_rule_add":
            answer_cb(cb_id); states[uid]="adm_rule_add_wait"
            edit(chat_id,mid,"➕ عبارت، پاسخ و زمان اختصاصی را با | جدا کن.\nقالب: عبارت|پاسخ|حداقل-حداکثر ثانیه\nمثال: سلام|سلام خوبی؟|10-30\nاگر زمان ندهی، 180-300 ثانیه ثبت می‌شود.",reply_markup=kb_admin_back()); return
        if data.startswith("adm_rdelay_"):
            rid = int(data[len("adm_rdelay_"):])
            c = db()
            row = c.execute("SELECT delay_min,delay_max FROM admin_reply_rules WHERE rule_id=?", (rid,)).fetchone()
            c.close()
            answer_cb(cb_id)
            if not row:
                edit(chat_id, mid, "❌ قانون پیدا نشد.", reply_markup=kb_admin_back())
                return
            states[uid] = f"adm_rule_delay_wait_{rid}"
            edit(chat_id, mid,
                 f"⏱ زمان فعلی این پاسخ: {row['delay_min']} تا {row['delay_max']} ثانیه\\n\\n"
                 "بازه جدید را فقط برای همین پاسخ بفرست.\\n"
                 "مثال: 10-30",
                 reply_markup=kb_admin_back())
            return
        if data.startswith("adm_re_"):
            rid=int(data[len("adm_re_"):]); answer_cb(cb_id); states[uid]=f"adm_rule_edit_wait_{rid}"
            c=db(); row=c.execute("SELECT trigger_text,answer_text,delay_min,delay_max FROM admin_reply_rules WHERE rule_id=?",(rid,)).fetchone(); c.close()
            if not row: edit(chat_id,mid,"❌ قانون پیدا نشد.",reply_markup=kb_admin_back()); return
            edit(chat_id,mid,f"✏️ قانون فعلی:\n{row['trigger_text']}|{row['answer_text']}|{row['delay_min']}-{row['delay_max']}\n\nمقدار جدید را به شکل عبارت|پاسخ|حداقل-حداکثر ثانیه بفرست.",reply_markup=kb_admin_back()); return
        if data.startswith("adm_rt_"):
            rid=int(data[len("adm_rt_"):]); c=db(); c.execute("UPDATE admin_reply_rules SET enabled=CASE enabled WHEN 1 THEN 0 ELSE 1 END WHERE rule_id=?",(rid,)); c.commit(); c.close()
            answer_cb(cb_id,"وضعیت تغییر کرد"); t,k=admin_rules_view(); edit(chat_id,mid,t,reply_markup=k); return
        if data.startswith("adm_rd_"):
            rid=int(data[len("adm_rd_"):]); c=db(); c.execute("DELETE FROM admin_reply_rules WHERE rule_id=?",(rid,)); c.commit(); c.close()
            answer_cb(cb_id,"قانون حذف شد"); t,k=admin_rules_view(); edit(chat_id,mid,t,reply_markup=k); return
        if data == "adm_delay":
            answer_cb(cb_id); a,b=get_reply_delay()
            edit(chat_id,mid,f"⏱ تأخیر فعلی: {a} تا {b} ثانیه\n\nبازه جدید را به شکل حداقل-حداکثر بفرست؛ مثال: 180-300",reply_markup=kb_admin_back())
            states[uid]="adm_delay_wait"; return
        if data == "adm_join":
            answer_cb(cb_id); c=db(); rows=c.execute("SELECT user_id,invite_url,status,details,created_at FROM responder_seen_links ORDER BY created_at DESC LIMIT 15").fetchall(); c.close()
            lines=["🔗 <b>گزارش آخرین لینک‌های عضویت</b>"]
            for r in rows:
                link=str(r['invite_url']); link=link if len(link)<90 else link[:87]+"..."
                lines.append(f"کاربر {r['user_id']} | {r['status']} | {link} | {str(r['details'])[:80]}")
            if not rows: lines.append("هنوز لینکی ثبت نشده است.")
            edit(chat_id,mid,"\n".join(lines),reply_markup=kb_admin_back()); return
        if data == "adm_user_features":
            answer_cb(cb_id); states[uid]="adm_user_features_wait"
            edit(chat_id,mid,"🆔 آیدی عددی کاربر را بفرست:",reply_markup=kb_admin_back()); return
        if data.startswith("adm_uf_reply_") or data.startswith("adm_uf_join_"):
            kind="reply_enabled" if data.startswith("adm_uf_reply_") else "join_enabled"
            target=int(data.rsplit("_",1)[1]); cur=get_feature(target,kind)
            set_feature(target,kind,"0" if cur=="1" else "1")
            answer_cb(cb_id,"تنظیم کاربر تغییر کرد"); edit(chat_id,mid,f"👤 کنترل قابلیت‌های کاربر <code>{target}</code>",reply_markup=kb_admin_user_features(target)); return

        if data == "adm_list":
            answer_cb(cb_id)
            text, kb = format_accounts_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        if data == "adm_stats":
            answer_cb(cb_id)
            total, active = count_accounts()
            t = (f"📊 <b>آمار ربات</b>\n"
                 f"━━━━━━━━━━━━━━━━━\n"
                 f"👥 کل کاربران: <b>{total}</b>\n"
                 f"🟢 فعال: <b>{active}</b>\n"
                 f"⚡ در حال اجرا: <b>{len(running)}</b>\n"
                 f"💬 پاسخگو و 🔗 عضویت خودکار فعال‌اند.")
            edit(chat_id, mid, t, reply_markup=kb_admin_back()); return

        if data == "adm_toggle_fw":
            FORWARD_ENABLED = not FORWARD_ENABLED
            answer_cb(cb_id, f"📩 فوروارد: {'✅ روشن' if FORWARD_ENABLED else '❌ خاموش'}", alert=True)
            edit(chat_id, mid, "🛡 <b>پنل مدیریت</b>:", reply_markup=kb_admin()); return

        if data == "adm_search":
            answer_cb(cb_id); states[uid] = "adm_search_wait"
            edit(chat_id, mid, "🔍 آیدی عددی کاربر:", reply_markup=kb_admin_back()); return

        if data == "adm_unlock":
            answer_cb(cb_id); states[uid] = "adm_unlock_wait"
            edit(chat_id, mid,
                 "🔓 <b>آزادسازی کاربر</b>\n"
                 "━━━━━━━━━━━━━━━━━\n"
                 "آیدی چت کاربر را بفرست تا قفل شماره‌ش باز بشه.\n"
                 "⚠️ شماره و سشن کاربر پاک میشه!",
                 reply_markup=kb_admin_back())
            return

        if data == "adm_bc":
            answer_cb(cb_id); states[uid] = "adm_bc_wait"
            edit(chat_id, mid,
                 "📨 <b>پیام همگانی</b>\n"
                 "━━━━━━━━━━━━━━━━━\n"
                 "می‌تونی <b>متن</b>، <b>عکس</b>، <b>فیلم</b>، <b>ویس</b>، <b>فایل</b>، "
                 "<b>استیکر</b> یا <b>گیف</b> بفرستی.\n\n"
                 "محتوا رو بفرست:",
                 reply_markup=kb_admin_back())
            return

        if data == "adm_bc_send":
            answer_cb(cb_id, "⏳ در حال ارسال...")
            bdata = broadcast_data.pop(uid, None)
            if not bdata:
                edit(chat_id, mid, "❌ داده‌ای یافت نشد.", reply_markup=kb_admin()); return
            edit(chat_id, mid, "⏳ در حال ارسال پیام به همه کاربران...\nصبر کن...")
            threading.Thread(target=do_broadcast, args=(bdata, chat_id), daemon=True).start()
            return

        if data == "adm_bc_cancel":
            answer_cb(cb_id, "❌ لغو شد")
            broadcast_data.pop(uid, None)
            edit(chat_id, mid, "🛡 <b>پنل مدیریت</b>:", reply_markup=kb_admin()); return

        # ═══════════ ساعت‌های گروهی ═══════════
        if data == "adm_groups":
            answer_cb(cb_id)
            text, kb = format_groups_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        if data.startswith("adm_gfont_"):
            gid = int(data[len("adm_gfont_"):])
            answer_cb(cb_id)
            g = get_group(gid)
            if not g:
                edit(chat_id, mid, "❌ گروه یافت نشد.", reply_markup=kb_admin_back()); return
            cur_name = FONTS.get(g["font_key"] or "normal", FONTS["normal"])[0]
            edit(chat_id, mid,
                 f"🎨 <b>فونت ساعت گروه</b>\n"
                 f"👥 <b>{g['chat_title'] or gid}</b>\n"
                 f"فونت فعلی: <b>{cur_name}</b>\n\n"
                 f"یک نمونه انتخاب کن:",
                 reply_markup=kb_gfonts(gid)); return

        if data.startswith("setgfont_"):
            rest = data[len("setgfont_"):]
            gid_str, _, font_key = rest.rpartition("_")
            try: gid = int(gid_str)
            except:
                answer_cb(cb_id, "❌ خطا", alert=True); return
            if font_key not in FONTS:
                answer_cb(cb_id, "❌ فونت نامعتبر", alert=True); return
            upsert_group(gid, font_key=font_key)
            font_name = FONTS[font_key][0]
            g = get_group(gid)
            if g and g["is_active"] == 1:
                r = running.get(g["uid"])
                if r and r.get("client"):
                    start_group_clock(gid, r["client"], g["uid"])
            answer_cb(cb_id, f"✅ فونت: {font_name}", alert=True)
            text, kb = format_groups_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        if data.startswith("adm_gtoggle_"):
            gid = int(data[len("adm_gtoggle_"):])
            g = get_group(gid)
            if not g:
                answer_cb(cb_id, "❌ یافت نشد", alert=True); return
            if g["is_active"] == 1:
                stop_group_clock(gid)
                answer_cb(cb_id, "⏹ خاموش شد", alert=True)
            else:
                r = running.get(g["uid"]) if g["uid"] else None
                if not r or not r.get("client"):
                    answer_cb(cb_id, "⚠️ اکانت مربوطه اجرا نمی‌شه", alert=True); return
                upsert_group(gid, is_active=1)
                start_group_clock(gid, r["client"], g["uid"])
                answer_cb(cb_id, "▶️ روشن شد", alert=True)
            text, kb = format_groups_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        if data.startswith("adm_gpre_"):
            gid = int(data[len("adm_gpre_"):])
            answer_cb(cb_id)
            states[uid] = f"gpre_wait_{gid}"
            g = get_group(gid)
            cur = g["prefix"] if g else ""
            edit(chat_id, mid,
                 f"✏️ <b>پیشوند نام گروه</b>\n"
                 f"👥 <b>{g['chat_title'] if g else gid}</b>\n"
                 f"پیشوند فعلی: «{cur or 'خالی (نام اصلی گروه)'}»\n\n"
                 f"متن جدید رو بفرست:\n"
                 f"• نقطه <code>.</code> = استفاده از نام اصلی گروه",
                 reply_markup={"inline_keyboard":[[{"text":"🔙 بازگشت","callback_data":"adm_groups"}]]})
            return

        if data.startswith("adm_gdel_"):
            gid = int(data[len("adm_gdel_"):])
            stop_group_clock(gid)
            delete_group(gid)
            answer_cb(cb_id, "🗑 حذف شد", alert=True)
            text, kb = format_groups_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        # ═══════════ مدیریت کاربران ═══════════
        if data.startswith("adm_view_"):
            target = int(data[len("adm_view_"):])
            answer_cb(cb_id)
            acc = get_acc(target)
            if not acc:
                edit(chat_id, mid, "❌ یافت نشد.", reply_markup=kb_admin_back()); return
            sess = "✅" if session_exists(target) else "❌"
            st = "🟢 فعال" if acc["is_active"] else "🔴 خاموش"
            is_run = "⚡ بله" if target in running else "—"
            font_name = FONTS.get(acc["clock_font"] or "normal", FONTS["normal"])[0]
            gcount = len(groups_of_uid(target))
            t = (f"👤 <b>اطلاعات کاربر</b>\n"
                 f"━━━━━━━━━━━━━━━━━\n"
                 f"🆔 <code>{acc['user_id']}</code>\n"
                 f"📱 شماره: <b>{acc['phone'] or '-'}</b>\n"
                 f"✏️ پیشوند: «{acc['name_prefix'] or ''}»\n"
                 f"🎨 فونت: {font_name}\n"
                 f"وضعیت: {st}\n"
                 f"در حال اجرا: {is_run}\n"
                 f"👥 گروه‌های فعال: <b>{gcount}</b>\n"
                 f"فایل سشن: {sess}\n"
                 f"📅 {(acc['created_at'] or '')[:16]}")
            kb = {"inline_keyboard":[
                [{"text":"⏹ متوقف","callback_data":f"adm_kill_{target}"}],
                [{"text":"🔓 آزادسازی","callback_data":f"adm_unlock_user_{target}"}],
                [{"text":"🗑 حذف","callback_data":f"adm_del_{target}"}],
                [{"text":"🔙 لیست","callback_data":"adm_list"}]]}
            edit(chat_id, mid, t, reply_markup=kb); return

        if data.startswith("adm_unlock_user_"):
            target = int(data[len("adm_unlock_user_"):])
            acc = get_acc(target)
            old_phone = acc["phone"] if acc else "-"
            admin_reset_user(target)
            answer_cb(cb_id, f"🔓 آزاد شد: {target}", alert=True)
            text, kb = format_accounts_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid,
                 f"✅ کاربر <code>{target}</code> آزاد شد.\n"
                 f"📱 شمارهٔ قبلی: <code>{old_phone}</code>\n\n" + text,
                 reply_markup=kb); return

        if data.startswith("adm_kill_"):
            target = int(data[len("adm_kill_"):])
            stop_all(target)
            answer_cb(cb_id, f"⏹ متوقف شد: {target}", alert=True); return

        if data.startswith("adm_del_"):
            target = int(data[len("adm_del_"):])
            stop_all(target)
            try:
                sp = get_session_path(target)
                for ext in ("", ".session", ".session-journal"):
                    p = sp + ext
                    if os.path.exists(p): os.remove(p)
            except: pass
            delete_account(target)
            answer_cb(cb_id, f"🗑 حذف شد: {target}", alert=True)
            text, kb = format_accounts_list()
            if kb is None: kb = kb_admin_back()
            edit(chat_id, mid, text, reply_markup=kb); return

        answer_cb(cb_id); return

    if data == "user_panel":
        answer_cb(cb_id)
        edit(chat_id, mid,
             build_user_panel_text(uid, header="👤 <b>پنل کاربری شما</b>"),
             reply_markup=kb_main_for(uid)); return

    if data == "exit":
        answer_cb(cb_id, "👋 خداحافظ!")
        states.pop(uid, None)
        edit(chat_id, mid,
             "🚪 <b>از پنل خارج شدید.</b>\n\n"
             "برای بازگشت دستور /start را ارسال کنید.")
        return

    if data == "back":
        answer_cb(cb_id); states.pop(uid, None)
        acc = get_acc(uid)
        if acc and acc["phone"] and session_exists(uid):
            edit(chat_id, mid,
                 build_user_panel_text(uid,
                     header="🏠 <b>منوی اصلی</b>\n\n🎛 <b>پنل کاربری شما</b>"),
                 reply_markup=kb_main_for(uid))
        else:
            edit(chat_id, mid, "🏠 <b>منوی اصلی:</b>", reply_markup=kb_main_for(uid))
        return

    if data == "login_start":
        answer_cb(cb_id)
        states[uid] = "wait_phone"
        edit(chat_id, mid,
             "📱 <b>ورود به حساب</b>\n"
             "━━━━━━━━━━━━━━━━━\n"
             "شماره موبایل خود را با کد +98 بفرستید:\n"
             "مثال: <code>+989123456789</code>",
             reply_markup=kb_back())
        return

    if data in ("toggle_reply", "toggle_clock_btn", "start_clock_btn", "stop_clock_btn"):
        if not get_acc(uid) or not session_exists(uid):
            answer_cb(cb_id, "❌ سشن حساب پیدا نشد.", alert=True); return
        current = get_feature(uid, "reply_enabled")
        set_feature(uid, "reply_enabled", "0" if current == "1" else "1")
        answer_cb(cb_id, "وضعیت پاسخگو تغییر کرد")
        edit(chat_id, mid, build_user_panel_text(uid), reply_markup=kb_main_for(uid)); return

    if data == "toggle_join":
        if not get_acc(uid) or not session_exists(uid):
            answer_cb(cb_id, "❌ سشن حساب پیدا نشد.", alert=True); return
        current = get_feature(uid, "join_enabled")
        set_feature(uid, "join_enabled", "0" if current == "1" else "1")
        answer_cb(cb_id, "وضعیت عضویت خودکار تغییر کرد")
        edit(chat_id, mid, build_user_panel_text(uid), reply_markup=kb_main_for(uid)); return

    if data == "act":
        acc = get_acc(uid)
        if acc and acc["phone"] and session_exists(uid):
            answer_cb(cb_id, "⏳ اتصال...")
            edit(chat_id, mid, "⏳ بررسی سشن...")
            res = check_session(uid, get_session_path(uid))
            if isinstance(res, tuple) and res[0] == "ok":
                info = res[1]
                r = start_full(uid)
                if isinstance(r, tuple) and r[0] == "ok":
                    upsert_acc(uid, is_active=1)
                    edit(chat_id, mid, build_user_panel_text(uid),
                         reply_markup=kb_main_for(uid))
                    return
            err = res[1] if isinstance(res, tuple) else str(res)
            edit(chat_id, mid, f"⚠️ سشن معتبر نبود:\n{err}\n\nدوباره شماره‌ت رو بفرست:",
                 reply_markup=kb_back())
            try:
                for ext in ("", ".session", ".session-journal"):
                    p = get_session_path(uid) + ext
                    if os.path.exists(p): os.remove(p)
            except: pass
            states[uid] = "wait_phone"; return

        answer_cb(cb_id); states[uid] = "wait_phone"
        edit(chat_id, mid,
             "📱 <b>شماره موبایل</b> با کد کشور:\n"
             "مثال: <code>+989123456789</code>",
             reply_markup=kb_back()); return

    if data == "setpre":
        answer_cb(cb_id); states[uid] = "wait_prefix"
        acc = get_acc(uid); cur = acc["name_prefix"] if acc else ""
        edit(chat_id, mid,
             f"✏️ <b>پیشوند فعلی:</b> «{cur or 'خالی (اسم اصلی)'}»\n\n"
             f"متن جدید را ارسال کن:\n"
             f"• برای استفاده از اسم خودت، نقطه <code>.</code> بفرست\n"
             f"• اگه خالی بذاری، اسم اصلی اکانت نمایش داده میشه",
             reply_markup=kb_back()); return

    if data == "setfont":
        answer_cb(cb_id)
        acc = get_acc(uid)
        cur = acc["clock_font"] if acc else "normal"
        cur_name = FONTS.get(cur, FONTS["normal"])[0]
        edit(chat_id, mid,
             f"🎨 <b>انتخاب فونت ساعت</b>\n\n"
             f"فونت فعلی: <b>{cur_name}</b>\n\n"
             f"یک نمونه انتخاب کن:",
             reply_markup=kb_fonts()); return

    if data.startswith("setfont_"):
        font_key = data[len("setfont_"):]
        if font_key not in FONTS:
            answer_cb(cb_id, "❌ فونت نامعتبر", alert=True); return
        upsert_acc(uid, clock_font=font_key)
        font_name = FONTS[font_key][0]
        sample = style_time(datetime.now().strftime("%H:%M"), font_key)
        answer_cb(cb_id, f"✅ فونت: {font_name}", alert=True)
        edit(chat_id, mid,
             build_user_panel_text(uid,
                 header=f"✅ <b>فونت تغییر کرد!</b>\nنمونه: <b>{sample}</b>\n\n"),
             reply_markup=kb_main_for(uid)); return

    if data == "stop":
        set_feature(uid, "reply_enabled", "0")
        answer_cb(cb_id, "⛔ پاسخگو خاموش شد")
        edit(chat_id, mid, build_user_panel_text(uid), reply_markup=kb_main_for(uid)); return

    if data == "status":
        answer_cb(cb_id)
        acc = get_acc(uid)
        if not acc or not acc["phone"]:
            edit(chat_id, mid, "❌ اکانتی ثبت نشده.", reply_markup=kb_main_for(uid)); return
        edit(chat_id, mid,
             build_user_panel_text(uid, header="📊 <b>وضعیت اکانت شما</b>"),
             reply_markup=kb_main_for(uid)); return

    if data == "relogin":
        acc = get_acc(uid)
        if not acc or not acc["phone"]:
            answer_cb(cb_id, "اکانتی نیست.", alert=True); return

        answer_cb(cb_id, "🔄")
        states[uid] = "wait_phone"
        edit(chat_id, mid,
             f"🔄 <b>لاگین مجدد</b>\n"
             f"━━━━━━━━━━━━━━━━━\n"
             f"📱 شماره ثبت‌شده: <code>{acc['phone']}</code>\n\n"
             f"ℹ️ <b>سشن و تنظیمات فعلی فعال باقی می‌مونن.</b>\n"
             f"پس از تأیید کد جدید، سشن تازه جایگزین میشه.\n\n"
             f"📱 شماره رو بفرست (باید همون شمارهٔ بالا باشه):",
             reply_markup=kb_back())
        return

    answer_cb(cb_id)

# ============================================================
# 🏁 main
# ============================================================
def list_owner_ids():
    ids = []
    for fn in os.listdir(DATA_DIR):
        m = re.fullmatch(r"owner_(\d+)\.db", fn)
        if m:
            ids.append(int(m.group(1)))
    return sorted(set(ids))

def migrate_legacy_db():
    """یک‌بار: داده‌های selfbot.db قدیمی بین صاحبان جدا تقسیم می‌شود."""
    if not os.path.exists(LEGACY_DB):
        return
    src_c = sqlite3.connect(LEGACY_DB)
    try:
        owners = set(ADMIN_IDS)
        try:
            owners |= {int(r[0]) for r in src_c.execute("SELECT user_id FROM accounts")}
        except sqlite3.Error:
            pass
        tables = [r[0] for r in src_c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    finally:
        src_c.close()
    for owner in owners:
        path = owner_db_path(owner)
        if os.path.exists(path):
            continue
        shutil.copyfile(LEGACY_DB, path)
        c = sqlite3.connect(path)
        for t in tables:
            cols = [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')]
            key = "user_id" if "user_id" in cols else ("uid" if "uid" in cols else None)
            if key:
                c.execute(f'DELETE FROM "{t}" WHERE "{key}" IS NOT ?', (owner,))
            elif not is_admin(owner):
                c.execute(f'DELETE FROM "{t}"')
        c.commit(); c.close()
        print(f"📦 دیتابیس جدا برای {owner} ساخته شد", flush=True)

def restore_all_sessions():
    for owner in list_owner_ids():
        with as_owner(owner):
            for acc in all_accounts():
                uid_acc = acc["user_id"]
                if not session_exists(uid_acc):
                    print(f"⚠️ [{uid_acc}] سشن ذخیره‌شده پیدا نشد؛ از ورود مجدد خودداری شد.")
                    continue
                try:
                    result = start_full(uid_acc)
                    print(f"🔄 بازیابی سشن {uid_acc}: {result}", flush=True)
                except Exception as exc:
                    print(f"⚠️ بازیابی {uid_acc}: {exc}", flush=True)

def main():
    if not BOT_TOKEN:
        print("❌ توکن تنظیم نشده؛ متغیر محیطی SPLUS_BOT_TOKEN را تنظیم کنید.", flush=True)
        return
    migrate_legacy_db()
    if not LIB_OK:
        print(f"⚠️ splusthon نصب نیست: {LIB_ERR}")
    else:
        print("✅ splusthon آماده است.")
    print("🤖 نسخه پاسخگو + عضویت خودکار؛ بدون ساعت و بدون پیام دوره‌ای")

    restore_all_sessions()

    print("🚀 پنل و شنونده‌ها اجرا شدند.", flush=True)
    offset = None
    err_count = 0
    while True:
        try:
            resp = get_updates(offset=offset, timeout=30)
            if not resp or not resp.get("ok"):
                err_count += 1
                time.sleep(min(3 * err_count, 30))
                continue
            err_count = 0
            for upd in resp.get("result", []):
                offset = upd["update_id"] + 1
                try:
                    if "message" in upd: handle_message(upd["message"])
                    elif "callback_query" in upd: handle_callback(upd["callback_query"])
                except Exception:
                    traceback.print_exc()
        except KeyboardInterrupt:
            print("خروج.")
            break
        except Exception as exc:
            print("خطای حلقه:", exc)
            time.sleep(3)

license_db().close()

if __name__ == "__main__":
    main()
