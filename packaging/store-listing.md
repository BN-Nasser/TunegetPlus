# Tuneget+ — Store listing (Snap `tuneget`, existing listing update to 1.4.0)

Snap: https://snapcraft.io/tuneget (publisher Mohamed Nasser, was 1.2.4 rev6)
Title: Tuneget+
Summary: Download YouTube & Spotify — preview, pick quality, done

## English description
Tuneget+ downloads YouTube videos and playlists and Spotify playlists with a
premium app window and a full terminal.

Paste links and preview exactly what will be fetched — real thumbnails, every
playlist item with title, channel and duration — then pick video quality or
audio only (mp3, m4a, opus), choose the folder, done.

- Queue: pause, resume, cancel, retry, schedule, speed limit; survives restarts
- SponsorBlock, subtitle language picker, chapters, trim a section
- Exact format table (resolution, fps, codec, size), filename templates, proxy
- Search, import list, channel subscriptions, library, health, self test
- Dark and light themes, keyboard friendly
- Terminal: `tuneget.tg <url>` opens a smart picker (video/audio, quality
  with sizes, format, folder, playlist item selection) — Enter approves;
  `tuneget.tg` alone opens a premium keyboard dashboard (Arabic labels)

Download only content you have the right to download.

## الوصف بالعربي
Tuneget+ بينزّل فيديوهات وقوائم يوتيوب وقوائم سبوتيفاي، بواجهة premium
وترمينال كامل.

الصق الروابط وشوف معاينة حقيقية قبل التنزيل — صور مصغرة وكل عنصر في القائمة
بعنوانه وقناته ومدته — واختار جودة الفيديو أو صوت بس (mp3/m4a/opus)
والمجلد، وخلاص.

- طابور: إيقاف واستئناف وإلغاء وإعادة وجدولة وحد سرعة، وبيفضل بعد إعادة التشغيل
- SponsorBlock، اختيار لغة الترجمة، فصول، قص جزء من الفيديو
- جدول صيغ دقيق (الدقة والحجم)، قوالب أسماء، بروكسي
- بحث واستيراد واشتراكات قنوات ومكتبة وفحص ذاتي
- ثيم داكن وفاتح
- ترمينال: `tuneget.tg <url>` بيفتح اختيار ذكي (فيديو/صوت، جودة بالحجم، فورمات، مجلد، اختيار عناصر البلاي ليست) وEnter للموافقة، و`tuneget.tg` لوحده داشبورد بالكيبورد وعربي

نزّل بس المحتوى اللي ليك حق تنزيله.

## Screenshots (in order)
1. tuneget-app/docs/download_dark.png — download + playlist preview
2. tuneget-app/docs/preview_dark.png — preview thumbnails
3. tuneget-app/docs/library_dark.png — library
4. tuneget-app/docs/settings_dark.png — settings & health
5. tuneget-app/docs/download_light.png — light theme
Icon: tuneget-app/assets/tuneget-icon-512.png (512×512)

## Publish steps (Mohamed's Snapcraft account, his Chrome)
1. CI builds `tuneget_1.4.0_amd64.snap` artifact (package.yml) — or build
   locally: `snapcraft` in repo root.
2. snapcraft.io → tuneget → Releases → upload the .snap, release to
   latest/stable.
3. Listing tab: paste title/summary/description above, replace screenshots
   with the 5 above in order, save.
   CLI alternative after `snapcraft login` on his machine:
   `snapcraft upload --release=stable tuneget_1.4.0_amd64.snap`

## apt route
- Now: `tunegetplus_1.4.0_all.deb` built by CI, attach to GitHub Release;
  install: `sudo apt install ./tunegetplus_1.4.0_all.deb`, then `tg <url>`
  (primary command; `tunegetplus`/`tuneget`/`tune` aliases also installed)
- PPA (needs Mohamed's Launchpad account + GPG key): create PPA
  `ppa:bn-nasser/tunegetplus`, then `debuild -S` + `dput` source package
  from this repo's debian/ packaging; users then:
  `sudo add-apt-repository ppa:bn-nasser/tunegetplus && sudo apt install tunegetplus`

> Gate (2026-12-23): terminal features landed in 1.4.0 (`tg` smart picker)
> and were re-tested (49 unit tests + real PTY video/playlist downloads).
> Upload only the 1.4.0 snap/deb built by CI from `main` after PR merge —
> not any 1.3.0 artifact.
