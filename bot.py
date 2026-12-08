"""Suraj's Telegram voice AI bot.
Voice note / text in -> Groq Whisper (speech to text) -> live web search (Tavily, optional)
-> Groq LLM answer in Hinglish -> edge-tts voice note + text out.
Env vars: TELEGRAM_TOKEN, GROQ_API_KEY, TAVILY_API_KEY (optional), OWNER_ID (optional, locks bot to you)
"""
import os, asyncio, tempfile, logging, datetime
import httpx
import edge_tts
from dotenv import load_dotenv
load_dotenv()
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, ContextTypes, filters

logging.basicConfig(level=logging.INFO)
TG = os.environ["TELEGRAM_TOKEN"]
GKEY = os.environ["GROQ_API_KEY"]
GURL = "https://api.groq.com/openai/v1"

def chat(model, messages, max_tokens):
    r = httpx.post(f"{GURL}/chat/completions", headers={"Authorization": f"Bearer {GKEY}"}, timeout=60,
                   json={"model": model, "messages": messages, "max_tokens": max_tokens})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"] or ""

def transcribe(data: bytes) -> str:
    r = httpx.post(f"{GURL}/audio/transcriptions", headers={"Authorization": f"Bearer {GKEY}"}, timeout=60,
                   files={"file": ("v.ogg", data)}, data={"model": "whisper-large-v3-turbo"})
    r.raise_for_status()
    return r.json()["text"]
TAVILY = os.environ.get("TAVILY_API_KEY")
OWNER = os.environ.get("OWNER_ID")
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
VOICE = os.environ.get("TTS_VOICE", "hi-IN-MadhurNeural")
history: dict[int, list] = {}

SYSTEM = ("You are Suraj's personal AI friend. Reply in short, casual Hinglish (2-4 sentences, it will be spoken aloud). "
          "Use the WEB RESULTS when given for anything current (news, prices, trains, weather, scores) and never invent facts. "
          "If unsure, say so.")

async def web_search(q: str) -> str:
    if not TAVILY:
        return ""
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {TAVILY}"},
                             json={"query": q, "max_results": 4, "include_answer": True, "topic": "general", "time_range": "week"})
            d = r.json()
        parts = [d.get("answer") or ""] + [f"- {x['title']}: {x['content'][:300]}" for x in d.get("results", [])]
        return "\n".join(p for p in parts if p)
    except Exception as e:
        logging.warning("search failed: %s", e)
        return ""

def needs_search(q: str) -> bool:
    out = chat("openai/gpt-oss-20b", [
        {"role": "system", "content": "Answer only YES or NO: does this message need current/real-time info from the internet?"},
        {"role": "user", "content": q}], 200)
    return "YES" in out.upper()

async def think(uid: int, text: str) -> str:
    h = history.setdefault(uid, [])
    ctx = await web_search(f"{text} (today {datetime.date.today():%d %b %Y})") if TAVILY and await asyncio.to_thread(needs_search, text) else ""
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime("%A %d %B %Y, %I:%M %p IST")
    msgs = [{"role": "system", "content": SYSTEM + f" Current date/time: {today}. Ignore web results that are clearly old."}] + h[-10:]
    msgs.append({"role": "user", "content": text + (f"\n\nWEB RESULTS:\n{ctx}" if ctx else "")})
    ans = (await asyncio.to_thread(chat, MODEL, msgs, 1200)).strip()
    h += [{"role": "user", "content": text}, {"role": "assistant", "content": ans}]
    return ans

async def speak(text: str) -> str:
    path = tempfile.mktemp(suffix=".mp3")
    await edge_tts.Communicate(text, VOICE).save(path)
    return path

def allowed(u: Update) -> bool:
    return not OWNER or str(u.effective_user.id) == OWNER

async def reply(u: Update, text: str):
    ans = await think(u.effective_user.id, text)
    await u.message.reply_text(ans)
    try:
        p = await speak(ans)
        with open(p, "rb") as f:
            await u.message.reply_voice(f)
        os.remove(p)
    except Exception as e:
        logging.warning("tts failed: %s", e)

async def on_voice(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not allowed(u): return
    await u.message.chat.send_action("record_voice")
    f = await (u.message.voice or u.message.audio).get_file()
    path = tempfile.mktemp(suffix=".ogg")
    await f.download_to_drive(path)
    with open(path, "rb") as a:
        text = await asyncio.to_thread(transcribe, a.read())
    os.remove(path)
    await reply(u, text)

async def on_text(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not allowed(u): return
    await u.message.chat.send_action("typing")
    await reply(u, u.message.text)

async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(f"Hey bro! Voice note bhejo ya likho. Tumhara ID: {u.effective_user.id}")

async def reset(u: Update, c: ContextTypes.DEFAULT_TYPE):
    history.pop(u.effective_user.id, None)
    await u.message.reply_text("Memory clear.")

app = Application.builder().token(TG).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("reset", reset))
app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
URL = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("WEBHOOK_URL")
if URL:  # cloud (Render): webhook mode, wakes up when Telegram sends a message
    app.run_webhook(listen="0.0.0.0", port=int(os.environ.get("PORT", 10000)), url_path="tg",
                    webhook_url=f"{URL.rstrip('/')}/tg", secret_token=__import__("hashlib").sha256(TG.encode()).hexdigest()[:48])
else:    # local / phone: polling mode
    app.run_polling()
