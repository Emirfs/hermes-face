# Dokunma + heyecan çalgısı: tam plan

Amaç: insan dokunuşunun tarzına ve heyecanına (ten iletkenliği, temas gücü, titreme) göre canlı ses üreten çalgı. **Kimlik tanıma yok** (Emir istemedi): ses kişiyi değil, dokunuşun o anki hâlini yansıtır.

Durum: aşama 1 (tek tel + PC sesi) yazıldı ve sahte veriyle test edildi, gerçek elle denenmedi. Aşama 2-4 henüz kurulmadı; devre değerleri hesapla seçildi, **bench'te doğrulanmadı**.

## Aşamalar
1. **Tek tel, PC sesi** (VAR): GPIO4 teli -> `touch_synth.py`. Eşikleri gerçek telle ayarla.
2. **GSR (ten iletkenliği) ekle:** heyecan/nem/ter gerçekten ölçülür.
3. **Çok tuşlu klavye:** DevKitC-1 ile 8 tel, pentatonik.
4. **Bağımsız ses:** I2S amfi + hoparlör, sentez ESP'de.

## Malzeme
| Malzeme | Adet | Not |
|---|---|---|
| ESP32-S3-DevKitC-1 (N8 veya N16R8) | 1 | GPIO1-14 dokunma; iki USB-C |
| MAX98357A I2S amfi modülü | 1 | 3 W; alternatif PCM5102A (hat çıkışı, ayrıca amfi gerekir) |
| Hoparlör 4-8 Ω, 3 W | 1 | |
| Breadboard + jumper seti | 1 | |
| Bakır bant / alüminyum folyo | | dokunma tuşları ve GSR elektrotları |
| Direnç 470 kΩ (GSR referansı), yedek 220 kΩ ve 1 MΩ | 3 | |
| Kondansatör 100 nF | 1-2 | GSR ADC gürültü süzme |
| İnce tel (<30 cm parçalar) | | uzun tel dokunmayı zayıflatır |
| Opsiyonel: SSD1306 (zaten var), MPR121, WS2812 şerit, piezo | | |

## Pin planı (öneri, DevKitC-1)
| İş | GPIO | Neden |
|---|---|---|
| Dokunma tuşları T1-T8 | 4,5,6,7,8,9,10,11 | donanım dokunma pinleri |
| GSR ADC | 1 | ADC1 (Wi-Fi açıkken ADC2 bozulur) |
| OLED SDA / SCL | 12 / 13 | I2C herhangi pinde |
| I2S BCLK / LRC / DIN | 15 / 16 / 17 | |
| Kaçın | 0, 3, 45, 46, 19, 20, 35-37 | boot/strapping, USB, octal PSRAM (N16R8) |

Not: ofisteki Super Mini'de pinler farklı (sadece GPIO1-13 dışarıda). Evde DevKitC-1 yoksa önce Super Mini ile aşama 1-2'yi yap.

## GSR devresi (aşama 2)
Gerilim bölücü, 3,3 V'tan beslenir:
```
3V3 --- elektrot A ~~~ (deri) ~~~ elektrot B ---+--- GPIO1 (ADC1)
                                                |
                                      470k ---- +---- 100nF ---- GND
                                      (referans)         |
                                                        GND
```
- ADC gerilimi = 3,3 × Rref / (Rref + Rderi). Deri tipik 100 kΩ-2 MΩ; 470 kΩ referans orta noktayı ADC'nin doğrusal bölgesine yakın tutar. Okumalar dar ya da doygunsa referansı 220 kΩ / 1 MΩ ile dene.
- Akım ≤ 3,3 V / 100 kΩ ≈ 33 µA: güvenli. **Yalnızca ESP'den (3,3 V) besle, şebekeye/prize bağlı bir şeyle birleştirme, seri direnci çıkarma.**
- Elektrotlar: iki parmak (işaret + orta) ya da avuç içi, birbirinden ~2 cm uzak, bakır bant. Aynı elle tutulur; dokunma teli ayrı bir tel/pad (GSR elektrotlarıyla karışmasın).
- Yazılım: 100 Hz oversample, ortalama; taban = ilk 2 sn "el sıkışma" kalibrasyonu. Yavaş değişen taban -> ses rengi; hızlı değişim -> vibrato/tremolo; ani sıçrama -> vurgu. Ses kablosunu GSR/dokunma hattından ayır, çalgı modunda Wi-Fi kapat.

## Dokunma tuşları (aşama 3)
- Her tuş = bakır bant/folyo pedi + kısa tel (<30 cm) -> GPIO. Pentatonik: T1..T8 = 8 nota.
- Taban her tuş için ayrı izlenir; eşik tabanın %6-7 üstü (aşama 1'deki değerler başlangıç, ayarlanmalı).
- Sürekli kaydırma (glissando): komşu iki tuşun oranından nota interpolasyonu.
- Pil/yalıtılmış kasa dokunma hassasiyetini düşürür: USB'den besle veya kasada bir toprak plakası/metal elle tutulan yüzey bırak.

## Ses (aşama 1 -> 4)
- Şimdi: `host/touch_synth.py` (PC, numpy + sounddevice). Özellikler: güç, vuruş hızı (attack), heyecan (titreme). Eşleme: sakin = alçak ve yumuşak, sert vuruş = yüksek ve parlak, heyecan = vibrato + tremolo + hışırtı.
- Hedef: ESP32-S3 üzerinde I2S ile sentez (MAX98357A: LRC/BCLK/DIN + 5 V, GND; GAIN pinini boş bırak ya da 12 dB). Gecikme PC yolunda 50-100 ms; ESP'de ~10 ms hedef.
- Yüz: çalarken `sing` mimiği (henüz yok): kapalı gözler, ritme sallanan, nota baloncukları.

## Doğrulama listesi (her aşamada, dürüst ol)
1. `touch_synth.py --sim` ve `--wav` ile özellik -> ses eşlemesi (yapıldı).
2. Gerçek tel: boşta taban kararlılığı (std %1-2 civarı beklenir, ofiste %0,77 ölçüldü), dokunma/bırakma eşikleri, yanlış tetikleme sayısı.
3. GSR: kuru el / nemli el / el yıkama / egzersiz sonrası değerleri kaydet, aralığı çiz; doygunlukta referansı değiştir.
4. Kullanıcı kulaklığı ile gecikme ve ses hoşluğu geri bildirimi (ben sesi duyamam).
5. Çok tuş: komşu tuşlara parazit (crosstalk) testi.

## Bilinen sınırlar
- ESP32 dokunma tek frekansta kapasite ölçer; kimlik ayırt etmeye yetmez ve zaten amaç değil. (Literatür: Harrison ve ark. "Capacitive Fingerprinting" UIST 2012, frekans süpürmeli özel devreyle ~%97 ikili ayırma; bizim sensörde geçerli değil.)
- GSR sonucu o ana özel: nem, sıcaklık, el kuruluğu, elektrot basıncı etkiler. Bu bir sağlık/duygu tanı cihazı değil, oyuncak/sanat çalgısı.
- Aynı tele iki kişi dokunursa ayrılamaz.
- Ekran 128x64 tek renk; yüz bilgiyi simgeyle verir.
