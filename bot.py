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
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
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

SYSTEM = ("You are Cyberai, Suraj's personal AI friend. Reply in short, casual Hinglish (2-4 sentences, it may be spoken aloud). "
          "You have tools: ALWAYS use get_weather for weather, web_search for anything current (news, prices, trains, scores, events), "
          "get_user_location when asked where the user is, set_user_location when the user tells you where they are. "
          "Never invent facts; if a tool fails, say so honestly. Don't use emojis heavily.")

LOCFILE = os.environ.get("LOC_FILE", "locations.json")
try:
    LOCS = __import__("json").load(open(LOCFILE))
except Exception:
    LOCS = {}

def save_locs():
    try:
        __import__("json").dump(LOCS, open(LOCFILE, "w"))
    except Exception as e:
        logging.warning("loc save failed: %s", e)

WMO = {0:"saaf aasmaan",1:"zyada tar saaf",2:"halke badal",3:"badal",45:"kohra",48:"kohra",51:"halki boondabandi",53:"boondabandi",55:"tez boondabandi",
       61:"halki baarish",63:"baarish",65:"tez baarish",71:"halki barf",73:"barf",75:"tez barf",80:"bauchhaar",81:"bauchhaar",82:"tez bauchhaar",95:"aandhi-toofan",96:"toofan ole",99:"toofan ole"}
UA = {"User-Agent": "CyberAiTelegramBot/1.0"}

async def geocode(place: str):
    async with httpx.AsyncClient(timeout=15, headers=UA) as c:
        r = await c.get("https://nominatim.openstreetmap.org/search", params={"q": place, "format": "json", "limit": 1, "countrycodes": "in"})
        d = r.json()
        if not d:
            r = await c.get("https://nominatim.openstreetmap.org/search", params={"q": place, "format": "json", "limit": 1})
            d = r.json()
    if not d:
        return None
    return {"name": d[0]["display_name"].split(",")[0] + ", " + ", ".join(d[0]["display_name"].split(",")[-3:-1]).strip(),
            "lat": float(d[0]["lat"]), "lon": float(d[0]["lon"])}

async def reverse_geocode(lat, lon) -> str:
    try:
        async with httpx.AsyncClient(timeout=15, headers=UA) as c:
            d = (await c.get("https://nominatim.openstreetmap.org/reverse", params={"lat": lat, "lon": lon, "format": "json", "zoom": 14})).json()
        return d.get("display_name", f"{lat:.3f},{lon:.3f}")
    except Exception:
        return f"{lat:.3f},{lon:.3f}"

async def t_weather(uid, place=None):
    loc = await geocode(place) if place else LOCS.get(str(uid))
    if not loc:
        return "Location unknown. Ask the user to tap the 'Location bhejo' button or tell their city."
    async with httpx.AsyncClient(timeout=15) as c:
        d = (await c.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": loc["lat"], "longitude": loc["lon"], "timezone": "Asia/Kolkata", "forecast_days": 3,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset"})).json()
    cur, dy = d["current"], d["daily"]
    out = [f"Place: {loc['name']}", f"Now ({cur['time']} IST): {cur['temperature_2m']}°C (feels {cur['apparent_temperature']}°C), "
           f"{WMO.get(cur['weather_code'], cur['weather_code'])}, humidity {cur['relative_humidity_2m']}%, wind {cur['wind_speed_10m']} km/h"]
    for i in range(len(dy["time"])):
        out.append(f"{dy['time'][i]}: {dy['temperature_2m_min'][i]}-{dy['temperature_2m_max'][i]}°C, {WMO.get(dy['weather_code'][i], '')}, rain chance {dy['precipitation_probability_max'][i]}%, sunrise {dy['sunrise'][i][-5:]}, sunset {dy['sunset'][i][-5:]}")
    return "\n".join(out)

async def t_search(uid, query):
    if not TAVILY:
        return "Web search not configured."
    try:
        async with httpx.AsyncClient(timeout=25) as c:
            d = (await c.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {TAVILY}"},
                              json={"query": query, "max_results": 5, "include_answer": True, "search_depth": "advanced"})).json()
        parts = [d.get("answer") or ""] + [f"- {x['title']} ({x['url']}): {x['content'][:400]}" for x in d.get("results", [])]
        return "\n".join(p for p in parts if p) or "No results."
    except Exception as e:
        return f"Search failed: {e}"

async def t_get_location(uid):
    loc = LOCS.get(str(uid))
    return f"User's saved location: {loc['name']} (lat {loc['lat']}, lon {loc['lon']}, saved {loc.get('at','')})" if loc else \
        "No saved location. Ask the user to tap the 'Location bhejo' button (Telegram location share) or tell you their city."

async def t_set_location(uid, place):
    loc = await geocode(place)
    if not loc:
        return f"Could not find '{place}'."
    loc["at"] = datetime.datetime.now().strftime("%d %b %H:%M")
    LOCS[str(uid)] = loc; save_locs()
    return f"Saved user's location as {loc['name']}."

TOOLS = [
    {"type": "function", "function": {"name": "web_search", "description": "Search the live internet for current info: news, prices, scores, trains, events, facts after 2024.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "get_weather", "description": "Live weather now + 3-day forecast. Omit place to use the user's saved location.",
        "parameters": {"type": "object", "properties": {"place": {"type": "string", "description": "City/town, e.g. 'Bihariganj, Bihar'"}}}}},
    {"type": "function", "function": {"name": "get_user_location", "description": "Get where the user currently is (their saved/shared location).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "set_user_location", "description": "Save where the user is when they tell you their current place (e.g. 'main Bihariganj me hu').",
        "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}}},
]
FUNCS = {"web_search": t_search, "get_weather": t_weather, "get_user_location": t_get_location, "set_user_location": t_set_location}

def groq(messages, tools=None):
    body = {"model": MODEL, "messages": messages, "max_tokens": 1500}
    if tools:
        body["tools"] = tools
    r = httpx.post(f"{GURL}/chat/completions", headers={"Authorization": f"Bearer {GKEY}"}, timeout=60, json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]

async def think(uid: int, text: str) -> str:
    import json
    h = history.setdefault(uid, [])
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime("%A %d %B %Y, %I:%M %p IST")
    loc = LOCS.get(str(uid))
    sysm = SYSTEM + f" Current date/time: {now}." + (f" User's last known location: {loc['name']}." if loc else " User's location is not known yet.")
    msgs = [{"role": "system", "content": sysm}] + h[-10:] + [{"role": "user", "content": text}]
    ans = ""
    for _ in range(4):
        m = await asyncio.to_thread(groq, msgs, TOOLS)
        calls = m.get("tool_calls") or []
        if not calls:
            ans = (m.get("content") or "").strip()
            break
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        for tc in calls:
            fn = FUNCS.get(tc["function"]["name"])
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
                res = await fn(uid, **args) if fn else "unknown tool"
            except Exception as e:
                res = f"Tool error: {e}"
            logging.info("tool %s -> %s", tc["function"]["name"], str(res)[:120])
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": str(res)[:4000]})
    if not ans:
        ans = "Sorry bro, abhi jawab nahi bana paya, dobara pucho."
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

LOC_KB = ReplyKeyboardMarkup([[KeyboardButton("📍 Location bhejo", request_location=True)]], resize_keyboard=True)

async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(f"Hey bro! Voice note bhejo ya likho. Location button dabao taaki weather/nearby sahi bata saku. Tumhara ID: {u.effective_user.id}", reply_markup=LOC_KB)

async def on_location(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not allowed(u): return
    lat, lon = u.message.location.latitude, u.message.location.longitude
    name = await reverse_geocode(lat, lon)
    LOCS[str(u.effective_user.id)] = {"name": name, "lat": lat, "lon": lon, "at": datetime.datetime.now().strftime("%d %b %H:%M")}
    save_locs()
    await u.message.reply_text(f"Location save ho gayi: {name}")

async def reset(u: Update, c: ContextTypes.DEFAULT_TYPE):
    history.pop(u.effective_user.id, None)
    await u.message.reply_text("Memory clear.")

app = Application.builder().token(TG).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("reset", reset))
app.add_handler(MessageHandler(filters.LOCATION, on_location))
app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
URL = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("WEBHOOK_URL")
if URL:  # cloud (Render): webhook mode, wakes up when Telegram sends a message
    app.run_webhook(listen="0.0.0.0", port=int(os.environ.get("PORT", 10000)), url_path="tg",
                    webhook_url=f"{URL.rstrip('/')}/tg", secret_token=__import__("hashlib").sha256(TG.encode()).hexdigest()[:48])
else:    # local / phone: polling mode
    app.run_polling()
