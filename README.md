# hermes-face

ESP32-S3 + SSD1306 OLED "masaüstü companion" yüzü: Hermes Agent sohbetlerine, Spotify'a, dokunmaya ve PC başındaki varlığına tepki verir. Dokunma teliyle çalgı prototipi de içerir.

Yapay zekâ ya da yeni oturum için asıl belge: **[AGENTS.md](AGENTS.md)** (mimari, kurulum, tuzaklar, plan, malzeme listesi).

Çalgı planı: **[INSTRUMENT_PLAN.md](INSTRUMENT_PLAN.md)**

Önizleme: `python host/face_render.py sheet preview_sheet.png`

Örnek `face_config.json` (repoda yok, kendin oluştur):
```json
{"context_tokens": 1000000, "night": "23:00-07:00", "breaks": ["12:30-13:30"],
 "gaze": true, "away_after": 480, "sleep_after": 2700,
 "touch_actions": {"2": "next", "3": "toggle", "4": "tickle"}}
```
