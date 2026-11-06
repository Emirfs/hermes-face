# AGENTS.md: Hermes yüz / dokunma çalgısı projesi (evdeki yapay zekâ için devir notu)

Kullanıcı: Emir. Türkçe, kısa ve net konuş. Kendin yap, "şunu çalıştır" deme (donanım takmak/dokunmak hariç).
Bu dosya ofis bilgisayarındaki oturumdan devredilir. Önce bunu oku, sonra "Durum" ve "Sıradaki işler"e bak.

## Proje özeti
ESP32-S3 + SSD1306 (128x64 OLED, I2C SDA=GPIO8, SCL=GPIO9, adres 0x3C) bir "masaüstü companion yüzü".
PC'deki Hermes Agent'a bağlı: sohbetlere, araç çalıştırmaya, Spotify'a, kullanıcının varlığına ve dokunmaya tepki verir.
Animasyon PC'de çizilir (Pillow), ESP sadece kareyi gösterir. Servis kapalıysa ESP kendi basit animasyonuna döner.

## Mimari
```
Hermes hook'ları (config.yaml hooks:) -> host/face_hook.py -> TCP 127.0.0.1:47811 -> host/face_daemon.py
face_daemon.py: ESP USB-seri portunu TEK başına tutar; 30 fps kare (0xA5 0x5A + 1024 bayt) gönderir, ESP 0x06 ACK döner
  - face_render.py   FaceEngine: yaylı geçişler, göz kırpma, kaşlar, ağız, süsler, 11+ mimik
  - Brain/Gestures   duygu zamanlayıcı, sevgi ölçeri, dokunuş çözümü, uyku/müzik/yokluk ortamı
  - Presence         imleç bakışı + GetLastInputInfo boşta süresi (içerik okumaz)
  - spotify_probe.py Hermes'in KENDİ venv Python'uyla çalışır, Hermes'in Spotify eklentisini kullanır (token'a dokunmaz)
ESP firmware (src/main.cpp, v0.6.0): kare göster, GPIO4 dokunma (EVT TOUCH 1/0), TSTREAM ham akışı, kendi yedek animasyonu
host/touch_synth.py: ham dokunmadan (UDP 47812) heyecan çıkarıp canlı ses (sounddevice)
host/doom_stream.py: Chocolate Doom'u görünmez pencerede çalıştırıp OLED'e akıtır
```

## Özellikler (hepsi ofiste çalıştı; * = gerçek donanımla/elle doğrulanmadı)
- Mimikler: idle happy thinking talking sad surprised sleepy love angry working music sleep pet
- Hermes tepkisi: düşünme, araç adı altyazısı (working), konuşma, cevap duygusu (sentiment sözlüğü), hata
- Yorgunluk: bağlam doluluğu (post_api_request usage / face_config.json context_tokens) -> göz kapağı, esneme, ter
- Ortam: gece 23-07 ve hafta içi 12:30-13:30 uyku, Spotify çalıyorsa kulaklık+şarkı adı, 8 dk boşta uyuklama, 45 dk uyku, geri dönünce karşılama*
- Dokunma (GPIO4 teli): kısa dokunuş=boop, 2x=Spotify sonraki*, 3x=oynat/duraklat*, 4x=gıdık, uzun temas=okşama(pet)*; sevgi ölçeri (face_state.json)
- Fare imlecini izleyen gözler (face_config.json gaze)
- Doom (klavye kancası ile görünmez pencere)
- Dokunma çalgısı prototipi: güç/vuruş hızı/titreme -> nota, şiddet, parlaklık, vibrato (--sim ile test edildi, gerçek elle çalınmadı*)

## Evde kurulum
Kısa yol: README'deki hızlı kurulum (`flash.py`, `install_hooks.py`, `setup_doom.py`). Aşağısı elle/ayrıntı.
1. Gerekenler: Python 3.12+, `pip install pillow numpy sounddevice pyserial platformio esptool`. Hermes Agent kurulu olmalı (Spotify bağlantısı ve hook'lar için).
2. `platformio.ini`: ESP32-S3, flash 4MB, `board_upload.flash_size = 4MB`, `default.csv`. 8MB varsayımı boot döngüsü yapar.
3. Firmware yükleme: PlatformIO'nun eski esptool'u bu kartın USB'sine bağlanamadı. Şunu kullan:
   `python -m esptool --port COMx --chip esp32s3 write-flash -z --flash-mode dio --flash-size 4MB 0x0 bootloader.bin 0x8000 partitions.bin 0xe000 <boot_app0.bin> 0x10000 firmware.bin`
   (dosyalar `.pio/build/<env>/`, boot_app0 PlatformIO paketinde `framework-arduinoespressif32/tools/partitions/`). Yazmadan önce `read-flash` ile yedek al. Servis portu tutuyorsa önce `face.py daemon-stop`.
4. Hermes hook'ları: `hermes config set hooks.<olay> '[{"command":"<python> <yol>/host/face_hook.py","timeout":8}]' --force` olayları: pre_llm_call pre_tool_call post_tool_call on_stream_start post_llm_call api_request_error on_session_start post_api_request. Sonra `shell-hooks-allowlist.json` onayı (`hermes hooks doctor`). face_hook.py içindeki `PY`/`PYW` yolunu evdeki Python'a göre düzelt (şu an C:/Python314).
5. Yollar kodda sabit: `C:/Python314/...`, `COM11`. Port otomatik bulunur (VID 303A), ama ev yolu farklıysa face_hook.py ve face_daemon.py içinde ara.
6. Doom: `doom/` klasörü repoda YOK. Chocolate Doom 3.1.0 win32 zip + shareware `doom1.wad` (MD5 f0cefca49926d00903cf57551d901abe) indirip `doom/` içine aç.
7. `face_config.json` (repoda yok, örnek: README): context_tokens, night, breaks, gaze, away_after, sleep_after, touch_actions.

## Tuzaklar (bunlar zaman kaybettirdi)
- ESP32-S3 portu açılınca resetlenir; istemci ilk PING'de cevap alamayabilir. Servis portu tek başına tutar.
- Eski bir `doom_stream.py` süreci kalırsa klavye kancası tüm tuşları yutar. `taskkill /F /PID`. Kancada "olayı geçir" (CallNextHookEx/return 0) kancayı öldürüyordu; her şey yutulur, çıkış Ctrl+Shift+Q.
- Hermes venv'inde pyserial yok; yüz servisi sistem Python'uyla, Spotify gözcüsü Hermes venv'iyle çalışır.
- Dokunma pini S3'te dokununca okuma ARTAR (boşta ~22000). Eşikler gerçek telle kalibre edilmedi.
- Doom ve eski Spotify token'ı: kullanıcı sohbet ederken `doom_stream.py` başlatma, klavyesini kilitler.
- Herhangi bir ESP32-S3 kartı çalışır (Super Mini şart değil); 4MB flash varsayılır.

## GİZLİLİK / repoya girmeyecekler
Flash yedekleri (`backup/*.bin`, içinde Wi-Fi/anahtar olabilir), `face_state.json`, `spotify_*.json`, loglar, Doom dosyaları, kimlik bilgisi. `.gitignore` bunları dışlar. Token/şifre yazma.

## Sıradaki işler (Emir'le konuşulan plan)
Çalgının tam planı (devre, pin, malzeme, test): **INSTRUMENT_PLAN.md**. Aşağıdakiler onun özeti.
1. **Dokunma çalgısını gerçek telle ayarla:** eşikler (touch_synth.py Features: 0.06 temas, 0.035 bırakış), `face_daemon.py` Gestures süreleri (0.35 sn okşama, 0.5 sn çoklu dokunuş). Çalarken yüz şarkı söylesin (yeni `sing` mimiği + ağız/ritim).
2. **Ten/heyecan sensörü (GSR):** iki elektrot (bakır bant/çelik) + 100k-1M seri direnç -> ADC1 pini (GPIO1-10; Wi-Fi açıkken ADC2 kullanma). Deri iletkenliği taban -> ses rengi, hızlı değişim -> vibrato. KİMLİK TANIMA YOK (Emir istemedi); ses dokunuşun duygusuna/heyecanına göre. Akım 3.3V + seri direnç, şebekeye bağlama.
3. **Çok tuşlu çalgı:** ESP32-S3-DevKitC-1 (GPIO1-14 dokunma). 8 tel pentatonik/klavye, tel uzunluğu <30 cm, ses kablosunu dokunma teline yaklaştırma, çalgı modunda Wi-Fi kapalı.
4. **Bağımsız ses:** I2S amfi MAX98357A + 3W hoparlör (ya da PCM5102A hat çıkışı); sentezi ESP'ye taşı (gecikme PC yolunda 50-100 ms).
5. Küçük fikirler: Hermes'e dokunma komutları (özet/dur/onay), bildirim yüzü, Pomodoro, saat/takvim, ses görselleştirici, mini oyunlar (Snake/Tetris/Pong), Tamagotchi katmanı.

## Alınacak malzeme listesi
ESP32-S3-DevKitC-1 (N8 veya N16R8), MAX98357A + 3W 4-8Ω hoparlör, breadboard + jumper seti, bakır bant/alüminyum folyo, GSR için 2 elektrot + 100k-1M dirençler, opsiyonel: MPR121, WS2812 şerit, piezo disk. Fiyat bilinmiyor; Robotistan/Direnc.net/Motorobit'te bak.

## Çalışma kuralları
- Ben ekranı/sesi/dokunmayı göremem: görünümü `python host/face_render.py sheet out.png` ile önizle, donanım etkisini kullanıcıya teyit ettir. "Çalışıyor" deme, neyi test ettiğini söyle.
- Firmware yazmadan önce yedek al; kullanıcı "yükleme" demişse yükleme.
- Hermes skill'i `hermes-face` (ofis Hermes'inde) bu bilginin kısa kopyasını tutar; evde de aynı adla bir skill oluşturabilirsin.
