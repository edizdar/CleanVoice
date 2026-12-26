<p align="center">
  <img src="assets/logo.svg" alt="CleanVoice Logo" width="96" height="96" />
</p>

<h1 align="center">CleanVoice</h1>

<p align="center">
  <strong>v1.3.2</strong> &middot; MIT License &middot; <a href="https://www.eroldizdar.tr">Erol Dizdar</a> &middot; <a href="https://github.com/edizdar/CleanVoice/wiki">Wiki (TR / EN)</a>
</p>

<p align="center">
  <img src="docs/screenshots/desktop-tr.png" alt="CleanVoice Desktop Screenshot" width="760" />
</p>

---

## Türkçe

**CleanVoice**, ses ve video dosyalarındaki gereksiz duraklamaları (sessizlikleri), nefes seslerini, düşünme/doldurma seslerini (`ha`, `hı`, `he`, `ııı`, `eee`, `aaa`, `ööö`, `hmm`, `mmm`, `um`, `uh`, `er`, `ah`), **tekrar/hatalı çekimleri** ve **küfürleri** otomatik tespit edip temizleyen yerel masaüstü/web uygulamasıdır.

### Ekran Görüntüleri
| Masaüstü | Tablet |
|---|---|
| ![Masaüstü](docs/screenshots/desktop-tr.png) | ![Tablet](docs/screenshots/tablet-tr.png) |

### Özellikler
- **Konuşma-Öncelikli Sessizlik Motoru + Silero VAD:** Önce `dB >= eşik` **veya** sinirsel Silero VAD ile konuşma bloklarını bulur; kısa duraklamaları köprüler, tekil tık/öksürük seslerini (`< min_speech_ms`) eler ve ön/arka koruma payı (`padding_before_ms` / `padding_after_ms`) uygular.
- **AI Hesapla Eşik Önerisi:** Tek tıkla kayıt ortamına uygun sessizlik eşiğini Silero VAD / Otsu bimodal analizle hesaplar.
- **Gömülü AI Motoru (`faster-whisper`):** Tek geçişli kelime zaman damgalarıyla doldurma sesleri, tekrar çekimler, küfürler, altyazı, bölüm ve viral klip önerileri üretir. Model ilk kullanımda `%LOCALAPPDATA%\CleanVoice\models` klasörüne otomatik indirilir. CUDA `cublas64_12.dll` yoksa otomatik CPU `int8` modunda çalışır.
- **AutoCut Video Stüdyo Özellikleri:**
  - **AutoCut Repeat:** Arka arkaya tekrarlanan veya hatalı başlatılan cümleleri yakalar; opsiyonel **Referans Metin** desteği sunar.
  - **AutoProfanity Filter:** Varsayılan TR/EN ve özel yasaklı kelimelere **1000 Hz bip sesi (`bleep`)**, **sessize alma (`mute`)** veya **kesme (`cut`)** uygular.
  - **AutoCaptions:** `SRT` / `VTT` dışa aktarma ve videoya gömülü `ASS` altyazı (**Sosyal Medya/Vurgulu**, **Klasik Sade**, **Kutu**).
  - **AutoZoom:** Kesim noktalarında dinamik punch-in yakınlaştırma (`1.08x`–`1.30x`).
  - **AutoResize:** `9:16` (Reels/Shorts/TikTok), `1:1` (Kare), `4:5` (Dikey) dönüşümü (**Kırp** / **Bulanık Arka Plan**).
  - **AutoChapters & AutoViral:** Kopyalanabilir YouTube bölüm listesi ve tek tıkla `9:16` kısa klip dışa aktarma.
  - **Audio Polish:** `-14 LUFS` ses dengeleme ve `80 Hz` yüksek geçiren gürültü filtresi.
  - **Arkaplan & Cızırtı Temizleme (v1.3.2):** FFmpeg `afftdn` tabanlı ayarlanabilir dip/arkaplan gürültüsü azaltma (`0–100%`) ve `adeclick` ile çıt/cızırtı giderme.
  - **NLE Dışa Aktarma:** Adobe Premiere Pro ve DaVinci Resolve uyumlu **CMX 3600 EDL** ve **FCPXML** zaman çizelgesi dışa aktarma.
- **Çift Zaman Çizelgesi & Manuel Düzenleme (v1.3.0):** Orijinal ve temizlenmiş akışı birlikte gösteren çift şeritli zaman çizelgesi, `1x`–`40x` yakınlaştırma ve kaydırma minimap'i, canlı senkronize oynatma imleci, **Kesimleri Atlayarak Önizleme**, kenar sürükleyerek kesim kırpma, manuel kesim ekleme/silme, geçiş dinleme ve geri alma (`Ctrl+Z`).
- **Etkileşimli Dalga Formu & Metin Editörü:** Normal kelimeye tıklayarak o ana atlama, üstü çizili kelimeye tıklayarak kesmeyi açıp kapatma, arama ve *"Yalnızca işaretliler"* filtresi.
- **Çift Dil (TR / EN) & Güncelleme Kontrolü:** Bayraksız `TR` / `EN` dil seçici ve çevrimdışı sessiz GitHub Releases sürüm kontrolü.

### Adım Adım Kullanım
1. **Releases** sayfasından `CleanVoice.exe` dosyasını indirin ve çift tıklayarak çalıştırın (veya kaynak koddan `baslat.bat`).
2. Ses veya video dosyanızı sürükleyip bırakın ya da **Dosya Seç** ile yükleyin.
3. Bir hazır profil (**Podcast**, **YouTube**, **Ders/Sunum**, **Agresif**, **Hassas**) seçin; isterseniz **AI Hesapla** ile sessizlik eşiğini ayarlayın.
4. **Analiz Et** butonuna tıklayın; işlem arka planda ilerleme göstergesiyle tamamlanır.
5. Dalga formu, segment listesi veya etkileşimli metin editöründen kesilecek bölümleri inceleyip onaylayın/hariç tutun.
6. **Temizle ve Dışa Aktar** ile **Kes & Birleştir** veya **Sessize Al** modunda çıktıyı oluşturun; `MP4`/`MP3`/`WAV`, `SRT`, `VTT`, `EDL` veya `FCPXML` olarak indirin.

Detaylı rehber için [GitHub Wiki (TR / EN)](https://github.com/edizdar/CleanVoice/wiki) sayfasına göz atın.

### Kaynak Koddan Çalıştırma ve Derleme
```powershell
.venv\Scripts\python.exe -m src.main
build_exe.bat
```

### Geliştirici ve Lisans
- **Geliştirici:** Erol Dizdar
- **Web Sitesi:** [https://www.eroldizdar.tr](https://www.eroldizdar.tr)
- **Lisans:** [MIT License](LICENSE)

---

## English

**CleanVoice** is a local desktop/web application that automatically detects and removes unnecessary silences, breath sounds, hesitation/filler sounds (`um`, `uh`, `er`, `ah`, `hmm`, `ha`, `hı`, `he`, `ııı`, `eee`, `aaa`, `ööö`, `mmm`), **repeated takes**, and **profanity** from audio and video files.

### Screenshots
| Desktop | Tablet |
|---|---|
| ![Desktop](docs/screenshots/desktop-tr.png) | ![Tablet](docs/screenshots/tablet-tr.png) |

### Features
- **Speech-First Silence Engine + Silero VAD:** Detects speech blocks first (`dB >= threshold` **or** neural Silero VAD), bridges short pauses, discards stray clicks (`< min_speech_ms`), and applies separate `padding_before_ms` / `padding_after_ms` buffers.
- **Calculate by AI Threshold:** One-click optimal silence threshold estimation via Silero VAD / Otsu bimodal analysis.
- **Embedded AI Engine (`faster-whisper`):** Single-pass word timestamps powering fillers, repeat detection, profanity filtering, captions, chapters, and viral clip scoring. Models auto-download to `%LOCALAPPDATA%\CleanVoice\models` on first run and fall back to CPU `int8` if CUDA `cublas64_12.dll` is missing.
- **AutoCut Video Studio Features:**
  - **AutoCut Repeat:** Detects consecutive retakes/false starts with optional **Reference Script** matching.
  - **AutoProfanity Filter:** Applies **1000 Hz bleep**, **mute**, or **cut** on default TR/EN and custom blocked words.
  - **AutoCaptions:** Exports `SRT`/`VTT` and burns animated `ASS` subtitles (**Social Highlight**, **Simple Clean**, **Dark Box**).
  - **AutoZoom:** Automatic punch-in zoom on alternating jump cuts (`1.08x`–`1.30x`).
  - **AutoResize:** Convert to `9:16` (Reels/Shorts/TikTok), `1:1` (Square), or `4:5` (Portrait) with **Crop** or **Blur Fill**.
  - **AutoChapters & AutoViral:** Ready-to-copy YouTube chapter timestamps and one-click `9:16` highlight clip export.
  - **Audio Polish:** `-14 LUFS` loudness normalization + `80 Hz` highpass filter.
  - **Denoise & Declick (v1.3.2):** Adjustable FFmpeg `afftdn` background noise reduction (`0–100%`) and `adeclick` crackle/click removal.
  - **NLE Export:** **CMX 3600 EDL** and **FCPXML** timeline export for Adobe Premiere Pro and DaVinci Resolve.
- **Dual Timeline & Manual Editing (v1.3.0):** Original and compacted cleaned tracks with dynamic time ruler, `1x`–`40x` zoom & pan minimap, synced live playhead with video/audio preview, **Skip Cuts Preview**, draggable cut edge trimming, manual cut add/delete, seam preview, and undo (`Ctrl+Z`).
- **Interactive Waveform & Transcript Editor:** Click normal words to seek, click strikethrough words to toggle cuts, search, and filter *"Flagged only"*.
- **Bilingual (TR / EN) & Update Check:** Built-in `TR` / `EN` language toggle and non-blocking offline-safe GitHub Releases check.

### Step-by-Step Usage
1. Download `CleanVoice.exe` from **Releases** and double-click to launch (or run `baslat.bat` from source).
2. Drag and drop an audio/video file or click **Choose File**.
3. Pick a preset (**Podcast**, **YouTube**, **Lecture**, **Aggressive**, **Gentle**) and optionally click **Calculate by AI** for the silence threshold.
4. Click **Analyze**; progress updates live in the background.
5. Review, preview, or toggle cuts directly on the waveform, segment list, or interactive transcript editor.
6. Click **Clean & Export** in **Jump Cut** or **Mute** mode, then download your cleaned media plus `SRT`, `VTT`, `EDL`, or `FCPXML` files.

See the [GitHub Wiki (TR / EN)](https://github.com/edizdar/CleanVoice/wiki) for full documentation.

### Run & Build from Source
```powershell
.venv\Scripts\python.exe -m src.main
build_exe.bat
```

### Developer & License
- **Developer:** Erol Dizdar
- **Website:** [https://www.eroldizdar.tr](https://www.eroldizdar.tr)
- **License:** [MIT License](LICENSE)
