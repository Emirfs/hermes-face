---
name: hermes-face
description: Use when driving the Hermes OLED face (mood, say).
---

# Hermes masaüstü companion yüzü (ESP32-S3 Super Mini + SSD1306)

Proje: bu reponun kökü (`hermes-face/`, nereye klonlandıysa; yollar repo köküne göre). Donanım: SSD1306 128x64, SDA=GPIO8, SCL=GPIO9, 0x3C.
ESP: ESP32-S3 (USB VID 303A, port otomatik bulunur; gerekirse `COMx` elle verilir).
Python: pyserial, platformio ve esptool kurulu olan Python (`pip install -r requirements.txt`).

## Mimari (otomatik tepki)
- `host/face_daemon.py`: ESP portunu tek başına tutar, 127.0.0.1:47811 üzerinden komut alır, kopunca yeniden bağlanır. Hook ilk çalıştığında kendiliğinden başlatır.
- `host/face_hook.py`: Hermes shell hook'u (config.yaml `hooks:`: pre_llm_call, pre_tool_call, post_tool_call, on_stream_start, post_llm_call, api_request_error, on_session_start). Her sohbette (masaüstü + Telegram) çalışır. Düşünme -> araç adı altyazısı -> konuşma -> duyguya göre mimik (mutlu, üzgün, aşık vb.) -> idle.
- Duygu sözlüğü `face_daemon.py` içinde (`sentiment()`); onay dosyası: `%LOCALAPPDATA%/hermes/shell-hooks-allowlist.json`.
- `working` mood: araç çalışırken (odaklı gözler + dönen simge, konuşma yok; araç çalışırken gelen on_stream_start 40 sn yok sayılır).
- Yorgunluk: `post_api_request` usage'ından bağlam doluluk oranı (varsayılan 200000 token; `hermes-face/face_config.json` {"context_tokens": N} ile değişir). Eşikler 0.30/0.55/0.80 -> `TIRED 1-3` (kapak, göz altı, esneme, ter). `face.py tired 0-3` elle dener.
- Ortam hâli (etkinlik yokken): uyku (gece 23:00-07:00 her gün, hafta içi 12:30-13:30 mola; `face_config.json` `night`/`breaks`) > müzik (Spotify çalıyorsa kulaklık + nota + şarkı adı) > idle. Spotify bilgisi `host/spotify_probe.py` ile gelir: Hermes venv Python'u + Hermes'in Spotify eklentisi (token'a dokunmaz), `spotify_status.json`'a yazar; servis başlatır. `face_config.json` `"spotify": false` kapatır. Elle `mood` 20 sn geçerlidir.
- Animasyon PC'de çizilir: `host/face_render.py` (FaceEngine: yaylı geçişler, kırpma, kaşlar, ağız, süslemeler; 4x süper-örnekleme). Servis 30 fps kare gönderir (0xA5 0x5A + 1024 bayt, ESP 0x06 ACK döner); servis yoksa firmware 0.4.0 kendi basit animasyonuna döner. Önizleme: `python host/face_render.py sheet out.png` (görsel olarak doğrula, firmware yazmadan iyileştir). Animasyon değişikliği sadece servisi yeniden başlatmayı gerektirir (`daemon-stop`, sonra bir hook/pythonw ile başlat).
- Doom: `python host/doom_stream.py` Chocolate Doom'u (hermes-face/doom, shareware doom1.wad MD5 f0cefca4...) açar, pencereyi PrintWindow ile yakalar (üstüne başka pencere gelse de çalışır), 128x64'e koyu eşleme+dither+kenar ile indirip servise `frame` komutuyla yollar (servis `override` 0.5 sn). Kapanınca yüz döner. Tuşlar PC klavyesinde, pencere odakta olmalı.
- Doom (pencere görünmez, klavye PC'de oyuna gider): `python host/doom_stream.py`. Pencere şeffaf+tıklama geçirgen, PrintWindow ile yakalanır. Klavye düşük seviyeli kancayla (WH_KEYBOARD_LL) TÜM tuşlar yutulup PostMessage ile Doom'a yollanır; ÇİKIS: Ctrl+Shift+Q (veya Esc>Quit). Ders: kanca "olayı geçir" yoluna (CallNextHookEx/return 0) girince ölüyor; hiç geçirme, her şeyi yut. Kullanıcı sohbet ederken başlatma (klavyesini kilitler). Doom kapanınca süreç watchdog ile ölür; eski süreç kalırsa kanca klavyeyi yutar, `taskkill /F /PID` ile öldür.
- Okşama: GPIO4 kapasitif dokunma (S3'te dokununca okuma ARTAR; boşta ~22000). Firmware 0.5.0 `EVT TOUCH 1/0` yollar, servis `pet` mimiği (kapalı mutlu gözler, kalpler, mırıldama titremesi) gösterir; bırakınca 2.5 sn sonra ortam hâli. Eşik tabanın %7 üzeri (`pollTouch`); `face.py touch` ham değeri yazar, tel takılıyken dokunup karşılaştır.
- Akıllı dokunma (host/face_daemon.py `Gestures`): kaldırma <0.35 sn = kısa dokunuş (boop: mutlu + kalp ölçer); 2 dokunuş = Spotify sonraki, 3 = oynat/duraklat, 4+ = gıdık (aşık "hihi"); >=0.35 sn temas = okşama (pet). `face_config.json` `touch_actions` {"2":"next","3":"toggle","4":"tickle"} ("off" kapatır). Spotify komutları `spotify_cmd.json` ile gozcuye gider (canlı denenmedi, sahte istemciyle doğrulandı). Sevgi ölçeri (bond 0-100, `face_state.json`, başlangıç 50): okşama/dokunma artır (saatte en çok +15), 2 saat dokunulmazsa saatte -1; yüksekte daha çok gülümser/yanak kızarır, <25 somurtur; 4 saat+ aradan sonra ilk okşama = şaşkın -> aşık -> pet ("özledim"). Gece uyurken dokunma 10 dk uyandırır.
- Varlık (host/face_daemon.py `Presence`, içerik okumaz): gözler fare imlecini izler (sanal masaüstü, imleç 6 sn hareketsizse rastgele bakışa döner; `face_config.json` `gaze:false` kapatır). GetLastInputInfo ile boşta süresi: `away_after` (480 sn) uyuklar (sleepy), `sleep_after` (2700 sn) uyur; dönünce "hos geldin", 1.5 sa+ yokluk sonrası "ozledim!" (sabah 5-11 "gunaydin!"). Gece 00-05 arası 10 dk+ aktifse saatte en çok 1 "gec oldu" (`late_nudge:false` kapatır). Kullanıcı PC başındayken canlı yokluk testi yapılamaz; Brain.presence_update'i sahte idle değerleriyle çağır.
- Dokunma çalgısı (host/touch_synth.py): firmware 0.6.0 `TSTREAM 1` ile ham GPIO4 değerini aktır (servis `tstream` komutuyla yeniler, UDP 127.0.0.1:47812). Kimlik tanımaz; güç/vuruş sertliği/titreme→nota, şiddet, parlaklık, vibrato. `--sim`/`--wav out.wav` tel olmadan test. Canlı: `python host/touch_synth.py` (PC varsayılan ses çıkışı). Eşikler (0.06 temas, 0.035 bırakış) gerçek telle kalibre edilmedi. Plan: GSR (ten iletkenliği) + çok tel + I2S amfi (ESP32-S3-DevKitC-1).
- Elle `mood` çağırmak normalde gerekmez; elle komut sonraki hook olayına kadar geçerlidir.

## Komutlar
- `face.py daemon-status` / `daemon-stop` / `status` / `mood <ad>` / `say "ASCII"` / `demo` (servis varsa ona yönlenir).
- Mood'lar: idle happy thinking talking sad surprised sleepy love angry. `say` en fazla 21 ASCII karakter.

## Firmware yükleme
- Önce `face.py daemon-stop` (port serviste açık), sonra `platformio.ini` (4MB flash, default.csv) ile derle.
- PlatformIO'nun esptool 4.5.1'i bu kartın USB'sine bağlanamıyor; `python -m esptool --port COMx --chip esp32s3 write-flash -z --flash-mode dio --flash-size 4MB 0x0 bootloader.bin 0x8000 partitions.bin 0xe000 <boot_app0.bin> 0x10000 firmware.bin` kullan (dosyalar `.pio/build/supermini_s3/`, boot_app0 platformio paketinde).
- 8MB varsayılan ayar boot döngüsüne sokar; flash_size=4MB şart.
- Yazmadan önce yedek al (`esptool read-flash 0 0x400000`). Kullanıcı "yükleme" dediyse yükleme yapma.

## Sorun giderme
- Port açılınca ESP resetlenir; doğrudan açılan istemci ilk PING'de cevap alamayabilir (servis bunu bekler).
- Servis log'u: `hermes-face/face_daemon.log`. ESP yoksa servis 3 sn'de bir yeniden dener.
