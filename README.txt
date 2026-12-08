CyberAi29_bot - Voice AI bot (Suraj)
=====================================
Tum voice note ya text bhejo -> bot sunega, zarurat ho to internet se live info dhoondega,
aur Hinglish me text + awaaz (voice note) me jawab dega.

KEYS (.env file me daalo, .env.example ko copy karke)
- TELEGRAM_TOKEN : BotFather wala token
- GROQ_API_KEY   : console.groq.com (free)
- TAVILY_API_KEY : tavily.com (free, 1000 search/month) - live news, prices, scores ke liye
- OWNER_ID       : /start pe bot tumhara ID batayega, daal do taaki sirf tum use karo

OPTION 1 - Phone pe free (Termux, Android)
1. F-Droid se Termux install karo (Play Store wala purana hai).
2. Termux me:
   pkg update && pkg install python ffmpeg unzip
   termux-setup-storage
   cd ~ && unzip /sdcard/Download/tg-voice-bot.zip && cd tg-voice-bot
   pip install -r requirements.txt
   cp .env.example .env && nano .env      (keys daalo, Ctrl+O save, Ctrl+X exit)
   termux-wake-lock
   python bot.py
3. Telegram me @CyberAi29_bot kholo, /start bhejo. Phone on + net on rahe tab tak bot chalega.

OPTION 2 - 24/7 cloud (Railway, ~$5/month after free trial credit)
1. Code ko GitHub repo me daalo, railway.app pe "Deploy from GitHub".
2. Variables tab me TELEGRAM_TOKEN, GROQ_API_KEY, TAVILY_API_KEY, OWNER_ID daalo.
3. Procfile already hai (worker: python bot.py). Deploy ho jaayega.

COMMANDS
/start - hello + tumhara ID
/reset - bot ki baat-cheet memory clear

NOTE: Telegram bots voice CALL nahi kar sakte - isliye voice-note se baat hoti hai.
Keys kabhi kisi ko mat bhejna, GitHub pe .env upload mat karna.
