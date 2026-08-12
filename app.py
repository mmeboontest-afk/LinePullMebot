"""
LINE bot: เก็บรายชื่อกลุ่มที่บอทอยู่ + ตอบคำสั่ง "โดนเตะอ่ะ"
Deploy target: Render (Web Service)

หมายเหตุสำคัญ (อ่านก่อนใช้):
- LINE Messaging API ไม่มี endpoint สำหรับ "สร้างลิงก์เชิญกลุ่ม" และไม่มีข้อมูล
  "ใครเป็นคนสร้างกลุ่ม" ให้ดึง ดังนั้นโค้ดนี้จะไม่แนบลิงก์เชิญ/ชื่อผู้สร้างกลุ่ม
  เพราะไม่มีข้อมูลจริงให้ใส่ (ใส่ของปลอมไปจะพังตอนรัน)
- ถ้าโดนเตะออกจากกลุ่ม วิธีกลับเข้าไปคือให้สมาชิกในกลุ่มกดเชิญกลับเข้ามาเอง
- Storage เป็น SQLite ไฟล์เดียว (bot.db) — Render free tier มี disk แบบ ephemeral
  (หายเวลา redeploy/restart) ถ้าอยากให้ข้อมูลอยู่ถาวรจริงๆ ต้องใช้ Render Disk
  แบบเสียเงิน หรือย้ายไปใช้ DB ภายนอกฟรีอย่าง Supabase/Turso แทน
- Render free tier จะ sleep เมื่อไม่มีคนเรียกนานๆ พอมี request ใหม่จะปลุกขึ้นมา
  (ใช้เวลาสองสามสิบวินาที) LINE webhook จะไม่พังจากเรื่องนี้ แค่รอบแรกช้าหน่อย
"""

import os
import sqlite3
import threading
from datetime import datetime, timezone

from fastapi import FastAPI, Request, HTTPException
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage,
    PushMessageRequest,
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    JoinEvent,
    LeaveEvent,
    MemberJoinedEvent,
)

# ---------- ตั้งค่าจาก Environment Variables (ไปตั้งใน Render > Environment) ----------
CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "")
CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
DB_PATH = os.environ.get("DB_PATH", "bot.db")
KICK_COMMAND = "โดนเตะอ่ะ"

if not CHANNEL_SECRET or not CHANNEL_ACCESS_TOKEN:
    print("[WARN] LINE_CHANNEL_SECRET / LINE_CHANNEL_ACCESS_TOKEN ยังไม่ถูกตั้งค่า")

configuration = Configuration(access_token=CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(CHANNEL_SECRET)

_db_lock = threading.Lock()


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS groups (
            group_id TEXT PRIMARY KEY,
            group_name TEXT,
            joined_at TEXT,
            left_at TEXT
        )
        """
    )
    return conn


def upsert_group(group_id: str, group_name: str):
    with _db_lock, get_conn() as conn:
        conn.execute(
            """
            INSERT INTO groups (group_id, group_name, joined_at, left_at)
            VALUES (?, ?, ?, NULL)
            ON CONFLICT(group_id) DO UPDATE SET
                group_name = excluded.group_name,
                left_at = NULL
            """,
            (group_id, group_name, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()


def mark_left(group_id: str):
    with _db_lock, get_conn() as conn:
        conn.execute(
            "UPDATE groups SET left_at = ? WHERE group_id = ?",
            (datetime.now(timezone.utc).isoformat(), group_id),
        )
        conn.commit()


def list_active_groups():
    with _db_lock, get_conn() as conn:
        rows = conn.execute(
            "SELECT group_name, group_id, joined_at FROM groups WHERE left_at IS NULL ORDER BY joined_at DESC"
        ).fetchall()
    return rows


def safe_get_group_name(api: MessagingApi, group_id: str) -> str:
    try:
        summary = api.get_group_summary(group_id)
        return summary.group_name or group_id
    except Exception:
        return group_id


# ---------- Webhook event handlers ----------

@handler.add(JoinEvent)
def on_join(event: JoinEvent):
    group_id = event.source.group_id
    with ApiClient(configuration) as client:
        api = MessagingApi(client)
        name = safe_get_group_name(api, group_id)
        upsert_group(group_id, name)


@handler.add(MemberJoinedEvent)
def on_member_joined(event: MemberJoinedEvent):
    # เผื่อกรณีบอทถูกนับเป็นสมาชิกใหม่ผ่าน event นี้ในบางเคส
    group_id = getattr(event.source, "group_id", None)
    if not group_id:
        return
    with ApiClient(configuration) as client:
        api = MessagingApi(client)
        name = safe_get_group_name(api, group_id)
        upsert_group(group_id, name)


@handler.add(LeaveEvent)
def on_leave(event: LeaveEvent):
    group_id = getattr(event.source, "group_id", None)
    if group_id:
        mark_left(group_id)


@handler.add(MessageEvent, message=TextMessageContent)
def on_message(event: MessageEvent):
    text = (event.message.text or "").strip()

    # อัปเดตชื่อกลุ่มทุกครั้งที่มีคนคุยในกลุ่ม (เผื่อ join event มาไม่ทัน)
    group_id = getattr(event.source, "group_id", None)
    if group_id:
        with ApiClient(configuration) as client:
            api = MessagingApi(client)
            name = safe_get_group_name(api, group_id)
            upsert_group(group_id, name)
        return  # คำสั่ง "โดนเตะอ่ะ" ใช้ได้เฉพาะแชท 1:1 กับบอทเท่านั้น

    if text == KICK_COMMAND:
        rows = list_active_groups()
        if not rows:
            reply_text = "ตอนนี้บอทไม่ได้อยู่ในกลุ่มไหนเลยครับ (หรือยังไม่มีข้อมูลบันทึกไว้)"
        else:
            lines = [f"บอทยังอยู่ในกลุ่มทั้งหมด {len(rows)} กลุ่ม:"]
            for name, gid, joined_at in rows:
                lines.append(f"- {name} (id: {gid})")
            lines.append(
                "\nหมายเหตุ: LINE ไม่มีลิงก์เชิญกลุ่มให้บอทสร้างเอง "
                "ถ้าโดนเตะจากกลุ่มไหน ต้องให้เพื่อนในกลุ่มนั้นกดเชิญกลับเข้ามาครับ"
            )
        reply_text = "\n".join(lines) if rows else reply_text

        with ApiClient(configuration) as client:
            api = MessagingApi(client)
            api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text=reply_text)],
                )
            )


# ---------- FastAPI (Render Web Service) ----------

app = FastAPI()


@app.get("/")
async def health():
    # Render ping path นี้เพื่อเช็คว่า service ยังมีชีวิตอยู่
    return {"status": "ok", "message": "LINE bot webhook running at /callback"}


@app.post("/callback")
async def callback(request: Request):
    signature = request.headers.get("X-Line-Signature", "")
    body = (await request.body()).decode("utf-8")
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid signature")
    return "OK"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
