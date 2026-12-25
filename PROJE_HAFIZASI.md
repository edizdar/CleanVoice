# PROJE HAFIZASI — CleanVoice
Son güncelleme: 2026-12-25 | Sürüm: v1.2.1 | Branch: (git reposu yok)

## 1. Amaç
Ses ve video dosyalarındaki gereksiz sessizlikleri, nefes seslerini, düşünme/doldurma seslerini (`ha`, `hı`, `he`, `ııı`, `eee`, `um`, `uh`...), tekrar çekimleri ve küfürleri temizleyen yerel masaüstü/web uygulaması. AutoCut benzeri AutoCaptions (`SRT`/`VTT`/`ASS`), AutoChapters, AutoViral, AutoZoom, AutoResize ve Premiere/Resolve (`EDL`/`FCPXML`) dışa aktarma sunar. Geliştirici: Erol Dizdar (`https://www.eroldizdar.tr`), Lisans: MIT.

## 2. Teknoloji ve Çalıştırma
- Teknoloji: Python 3.10, FastAPI, Uvicorn, NumPy, `faster-whisper`, `onnxruntime` (Silero VAD), `imageio-ffmpeg`, Pillow, `pystray`, PyInstaller 6.22.3, HTML5/CSS3/Vanilla JS (`TR`/`EN`).
- Kaynak çalıştır: `baslat.bat` veya `.venv\Scripts\python.exe -m src.main`
- Test paketi: `.venv\Scripts\python.exe tests\test_suite.py` (22/22 geçti)
- Derle: `build_exe.bat` -> `dist\CleanVoice.exe` (`143.2 MB`, `faster-whisper` + `onnxruntime` + `imageio-ffmpeg` gömülü)
- Sürüm: `dist\CleanVoice.exe --version` (`CleanVoice v1.2.1`)

## 3. Dosya Haritası
| Dosya / Klasör | Görevi |
|---|---|
| `src/main.py` | CLI (`--version`, `--port`, `--no-browser`), `--noconsole` log yönlendirme, sistem tepsisi |
| `src/server.py` | FastAPI REST API (`/api/info`, `upload`, `auto-threshold`, `analyze`, `process`, `status`, `media`, `download`, `export`, `viral-clip`, `download-clip`, `shutdown`) |
| `src/processor.py` | Oturum/kilit yönetimi, ön ayarlar (`PRESETS`), `protect_speech_segments`, kovalı `merge_detected_segments`, arka plan analiz ve dışa aktarma |
| `src/acoustic_engine.py` | Parçalı `_frame_features`, Silero VAD + konuşma-öncelikli sessizlik motoru (`pre_padded=True`), `estimate_optimal_threshold`, nefes/mırıltı tespiti, 8/16/24/32-bit PCM yükleme |
| `src/ai_engine.py` | Tek geçişli `faster-whisper`, Windows `cublas64_12.dll` kontrolü + CPU `int8` geri dönüş, Türkçe ek/tek harf filtresi |
| `src/autocut_features.py` | Tekrar çekim (`reference_script`), küfür filtresi, `SRT`/`VTT`/`ASS`, `chapters`, `viral_clips`, NDF `EDL`, XML/URI kaçışlı NTSC `FCPXML` |
| `src/ffmpeg_utils.py` | `-/filter_complex`, 25'li `volume` zinciri, 20'li toplu Jump Cut (`len(kept) > 25`), `qsin` geçiş, complement-gated bleep (`normalize=0`), `AutoZoom`, `AutoResize`, `ASS` gömme (`'\\\''` kaçışı) |
| `src/paths.py`, `src/version.py`, `src/updater.py` | PyInstaller yolları (`%LOCALAPPDATA%\CleanVoice`), sürüm metadatası, sessiz çevrimdışı güncelleme kontrolü |
| `web/index.html`, `styles.css`, `i18n.js`, `app.js`, `manifest.json` | Responsive `TR`/`EN` arayüz (170/170 anahtar eşit), dalga formu, etkileşimli metin editörü, `AI Hesapla` eşik butonu |
| `assets/` | `logo.svg`, `favicon.svg`, `icon.ico`, `icon-192.png`, `icon-512.png`, `apple-touch-icon.png` |
| `tests/test_suite.py`, `tests/generate_icons.py` | 22 senaryoluk uçtan uca test paketi ve simge üreticisi |
| `CleanVoice.spec` | PyInstaller tek dosya (`--noconsole`) paketleme ayarı |

## 4. Alınan Kritik Kararlar
- FFmpeg 9.x uyumu: `-filter_complex_script` yerine `-/filter_complex` ve BOM'suz UTF-8 (`newline="\n"`) filtre dosyası kullanılır.
- Konuşma-öncelikli mimari: Önce `dB >= eşik` VEYA Silero VAD konuşma blokları bulunur, kısa duraklamalar köprülenir, `< min_speech_ms` tık sesleri atılır, `padding_before/after` eklenir (`pre_padded=True`, dalga formunda WYSIWYG).
- CUDA `cublas64_12.dll` yoksa `faster-whisper` otomatik CPU `int8` modunda çalışır.
- Uzun videolarda FFmpeg ifade ve bellek taşmasını önlemek için `volume` 25'li zincirlenir, Jump Cut `len(kept) > 25` iken 20'li parçalar halinde işlenip `concat` demuxer ile birleştirilir.
- `compute_keep_intervals`: `pre_padded=True` -> `0ms`, `source="ai"` -> `min(pad, 20ms)`, `type="breath"` -> `min(pad, 30ms)`.
- `merge_detected_segments`: `(type == "profanity", enabled, bool(pre_padded))` kovalarıyla birleştirme yapılır.
- Yerel modeller `%LOCALAPPDATA%\CleanVoice\models`, geçici oturumlar `sessions`, loglar `logs\cleanvoice.log` altındadır.

## 5. Mevcut Durum
- Tamamlanan: `v1.2.1` derlendi (`dist\CleanVoice.exe`), `py_compile`, `node --check web/app.js web/i18n.js`, DOM/i18n (`111` ID, `170/170` TR/EN), `tests\test_suite.py` (`22/22`), gerçek ses dilimleri (`f0ffc8e06b72\analysis.wav`, `0` çakışma) ve `D:\Bi Göz At\hukuk\Maaş Haciz Talebi Dilekçe Örneği.mp4` (`79.46s`, `1920x1080`) tam uçtan uca `.exe` testi geçti (`cut` `36.5s`, `mute` `79.46s`, `9:16 blur` `720x1280`, `SRT`/`VTT`/`EDL`/`FCPXML` geçerli).
- Yarım kalan: Yok.

## 6. Bilinen Sorunlar ve Yapılacaklar
- [ ] `audio_polish=true` (`loudnorm`) çıktıyı `96000 Hz` örneklemeye yükseltiyor (oynatma/senkron sorunsuz); gerekirse `-ar 48000` / kaynak örnekleme sabitlenebilir.
- [ ] `dist_v111`, `dist_v112`, `dist_v113`, `dist_v120` eski yedek klasörleri kullanıcı isterse temizlenebilir (güncel sürüm `dist\CleanVoice.exe`).
- [ ] `DEFAULT_FILLERS` içindeki ünlemler (`oh`, `ha`, `he`) nadir yanlış pozitif üretebilir.
- [ ] AutoB-Roll harici API anahtarı gerektirdiği için çevrimdışı kapsamda eklenmedi.

## 7. Dikkat Edilecek Kurallar
- `src/ffmpeg_utils.py` içindeki `_escape_ass_path` (`'\\\''`), `amix ...:normalize=0`, `-/filter_complex` ve `pre_padded` mantığını bozma.
- `api_download_clip` güvenlik kısıtı (`clip_` öneki + `.mp4`/`.mp3` uzantısı) korunmalı.
- `web/i18n.js` içinde bayrak emojisi ve `GB`/`UK`/`US` kodları kullanma; yalnızca `TR` / `EN`.
- `kodlama` standardı gereği her derlemede sürümü (`src/version.py`, `pyproject.toml`, `web/index.html`, `README.md`) tutarlı artır; izinsiz GitHub push/tag/release yapma.
- `cleanvoice.log` içindeki Windows asyncio `WinError 10054` satırları kapanan istemci soketlerinden kaynaklanır (zararsız).
