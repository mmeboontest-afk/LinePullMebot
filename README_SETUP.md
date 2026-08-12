# วิธีตั้งค่าบน Render

## 1. สร้าง Web Service ใหม่บน Render
- New > Web Service > เชื่อม GitHub repo ที่มี `app.py` + `requirements.txt`
  (หรือใช้ "Deploy from a Git URL" ถ้าไม่มี repo ก็ต้อง push ไฟล์ขึ้น GitHub ก่อน)
- **Runtime**: Python 3
- **Build Command**: `pip install -r requirements.txt`
- **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- **Instance Type**: Free

## 2. ตั้ง Environment Variables (Render > service > Environment)
- `LINE_CHANNEL_SECRET` — จาก LINE Developers Console > Basic settings
- `LINE_CHANNEL_ACCESS_TOKEN` — จาก LINE Developers Console > Messaging API > Issue

⚠️ ถ้าเคยใส่ token ตัวเก่าไว้ในสคริปต์ที่ไม่ใช่ของตัวเอง (เช่นที่ Gemini ให้มา)
ให้ไป **Issue token ใหม่** ใน LINE Developers Console ก่อน แล้วใส่ตัวใหม่ที่นี่

## 3. ตั้ง Webhook URL ใน LINE Developers Console
Render จะให้ URL แบบ `https://<service-name>.onrender.com` มา ให้ตั้ง:
```
https://<service-name>.onrender.com/callback
```
เปิด "Use webhook" และเปิด "Allow bot to join group chats" ในหน้า Messaging API tab

## 4. ทดสอบ
- เชิญบอทเข้ากลุ่ม LINE ตามปกติ (บอทจะบันทึกชื่อกลุ่มอัตโนมัติ)
- เตะบอทออกจากกลุ่ม → ระบบจะมาร์คว่ากลุ่มนั้น "ออกแล้ว"
- ไปแชท 1:1 กับบอท พิมพ์ `โดนเตะอ่ะ` → บอทจะแจ้งรายชื่อกลุ่มที่ยังอยู่

## ข้อจำกัดที่ควรรู้
- ไม่มีลิงก์เชิญกลุ่มให้บอทสร้างเอง (LINE Messaging API ไม่รองรับ) — ต้องให้คนในกลุ่มเชิญกลับ
- ไม่มีข้อมูล "ใครสร้างกลุ่ม" ให้ดึงจาก API
- Render free tier: service จะ sleep เมื่อไม่มีคนเรียกนานๆ พอมี request ใหม่จะปลุกขึ้นมา
  (ช้ารอบแรกไม่กี่สิบวินาที ไม่ใช่บั๊ก)
- ไฟล์ `bot.db` (SQLite) เป็น ephemeral disk — หายเวลา redeploy/restart
  ถ้าอยากให้ข้อมูลอยู่ถาวร ต้องเปิด Render Disk (มีค่าใช้จ่าย) หรือย้ายไปใช้
  DB ภายนอกฟรีอย่าง Supabase/Turso
