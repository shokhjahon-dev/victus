---
name: victus
description: Avtomatik video montaj. Foydalanuvchi video fayl yoki video papkasini berganida (.mp4, .mov, .mkv, .webm, .avi, .m4v va h.k.) shu skilldan foydalaning, hatto u hech narsa so'ramagan yoki faqat fayl yo'lini yozgan bo'lsa ham. "Montaj qil", "videoni kes", "videolarni ula", "reels qil", "jim joylarni olib tashla", "subtitr qo'y", "sarlavha qo'sh", "edit this video", "cut the video", "смонтируй видео" kabi so'rovlarda ham ishlating. Bitta buyruq jimlikni kesadi, bo'laklarni ulaydi, ovozni tekislaydi, Whisper bilan avtomatik subtitr qo'yadi, formatni tanlaydi va tayyor mp4 chiqaradi.
---

# Victus — avtomatik video montaj

Foydalanuvchi video beradi va tayyor montajni kutadi. U savol-javobni xohlamaydi: shuning uchun avval montaj qiling, keyin nima qilganingizni ayting. Asl fayl hech qachon o'zgarmaydi (natija doim yangi faylga yoziladi), demak noto'g'ri taxmin arzon turadi va uni qayta ishga tushirib tuzatish mumkin.

## Asosiy ish

Video berilganda darhol bitta buyruqni ishga tushiring:

```bash
python3 <skill-papkasi>/scripts/victus.py run <video yoki papka> [yana videolar...]
```

Bir nechta fayl berilgan tartibda ulanadi; papka berilsa ichidagi videolar nom bo'yicha tartiblanadi.

Foydalanuvchi aniq aytgan narsalarnigina bayroq qilib qo'shing, qolganini skript o'zi hal qiladi:

| Foydalanuvchi aytdi | Bayroq |
|---|---|
| vertikal, reels, shorts, tiktok | `--format 9x16` |
| gorizontal, youtube | `--format 16x9` |
| kvadrat | `--format 1x1` |
| o'lchamini o'zgartirma | `--format orig` |
| qora chiziqlar bo'lmasin / to'ldir | `--fit crop` |
| hech narsa kesilmasin / to'liq ko'rinsin | `--fit pad` |
| sarlavha matni berdi | `--title "matn"` |
| .srt yoki .ass subtitr fayli berdi | `--subs fayl.srt` |
| pauzalarni kesma | `--no-silence` |
| subtitr kerak emas | `--no-subs` |
| nutq tilini aytdi (o'zbekcha, ruscha...) | `--lang uz`, `--lang ru` |

Skript tugagach, uning qisqa xulosasini foydalanuvchiga o'z so'zingiz bilan yetkazing: natija fayli qayerda, davomiyligi, nima kesilgani. `DIQQAT` qatori bo'lsa, uni albatta ayting, chunki bu so'ralgan narsa bajarilmaganini bildiradi.

## Avtomatik subtitr

Videoda ovoz bo'lsa, skript nutqni Whisper (`faster-whisper`) bilan matnga aylantiradi, subtitrni videoga yozadi va `.srt` faylni natija yonida qoldiradi. Vaqtlar jimlik kesilgandan keyingi videoga moslab hisoblanadi, shuning uchun alohida sinxronlash kerak emas.

Tilni Whisper o'zi aniqlaydi. Foydalanuvchi tilni aytgan bo'lsa yoki xulosada noto'g'ri til chiqsa, `--lang` bilan qayta ishga tushiring: qisqa yoki shovqinli yozuvda avtomatik aniqlash adashadi. Matnda xato ko'p bo'lsa, kattaroq modelni taklif qiling (`config set whisper_model medium`); u aniqroq, lekin sekinroq. O'zbek tilida Whisper rus va ingliz tiliga qaraganda ko'proq xato qiladi, buni foydalanuvchiga oldindan ayting va `.srt` faylni tuzatib, `--subs` bilan qayta chiqarish mumkinligini eslating.

`faster-whisper` o'rnatilmagan yoki model yuklanmagan bo'lsa, video subtitrsiz chiqadi va `DIQQAT` qatori sababini aytadi.

## Besh modul

Hammasi `scripts/victus.py` ichida va `run` buyrug'ida o'zi ishga tushadi. Ularni alohida chaqirish shart emas.

1. **setup** — `ffmpeg` borligini tekshiradi, `victus-out/` va `.victus/` papkalarini yaratadi. `ffmpeg` bo'lmasa, o'rnatish havolasi bilan to'xtaydi.
2. **route** — har bir videoni o'lchaydi va yo'lni tanlaydi: yotiq video 16:9, tik video 9:16, kvadratga yaqini 1:1 bo'ladi; ovozi bor videoda jimlik kesiladi, ovozsizida yo'q.
3. **mem** — sozlamalar `.victus/config.json` da, bajarilgan ishlar `.victus/history.jsonl` da saqlanadi. Shu sababli foydalanuvchidan bir narsani ikki marta so'rash kerak emas.
4. **headroom** — `ffmpeg`ning uzun chiqishi `victus-out/logs/` ga yoziladi, suhbatga faqat bir necha qatorli xulosa tushadi. Log faylni faqat xato chiqqanda o'qing.
5. **observer** — foydalanuvchi tuzatishlarini yig'adi va takrorlanganini standart qilishni taklif qiladi (pastga qarang).

## Tuzatishlarni kuzatish

Foydalanuvchi natijani tuzattirsa ("yo'q, vertikal qil", "pauzalar juda qisqa kesilibdi"), videoni yangi bayroq bilan qayta chiqaring va tuzatishni yozib qo'ying:

```bash
python3 <skill-papkasi>/scripts/victus.py observe "vertikal so'radi" --setting format=9x16
```

`--setting` faqat tuzatish biror sozlamaga to'g'ri kelganda qo'shiladi. Xulosada `KUZATUV` qatori chiqsa, demak bir xil tuzatish ikki marta takrorlangan: foydalanuvchiga uni doimiy qilishni taklif qiling va rozi bo'lsa saqlang:

```bash
python3 <skill-papkasi>/scripts/victus.py config set format 9x16
```

Standartni o'zingizcha o'zgartirmang. Bitta videoga tegishli istak keyingi hamma videoga tatbiq bo'lib qolmasligi kerak, shuning uchun bu qaror foydalanuvchiniki.

## Sozlamalar

`config show` hammasini ko'rsatadi, `config set <kalit> <qiymat>` o'zgartiradi.

| Kalit | Standart | Ma'nosi |
|---|---|---|
| `format` | `auto` | `auto`, `16x9`, `9x16`, `1x1`, `orig` |
| `fit` | `auto` | `pad` qora chiziq qo'shadi, `crop` chetini kesadi; `auto` yo'nalish o'zgarsa kesadi |
| `cut_silence` | `true` | jim pauzalarni kesish |
| `silence_db` | `-35` | shundan past ovoz jimlik; shovqinli yozuvda `-30` ga ko'taring |
| `silence_min` | `0.7` | shuncha soniyadan uzun pauza kesiladi |
| `silence_pad` | `0.15` | gap chetida qoldiriladigan nafas; gap uzilib qolsa oshiring |
| `normalize_audio` | `true` | ovoz balandligini tekislash (-16 LUFS) |
| `title_seconds` | `3` | sarlavha ekranda turadigan vaqt |
| `auto_subs` | `true` | Whisper bilan avtomatik subtitr |
| `whisper_model` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3`; kattasi aniqroq va sekinroq |
| `subs_lang` | `auto` | nutq tili: `auto` yoki `uz`, `ru`, `en` kabi kod |
| `crf` | `20` | sifat; kichikroq son yuqori sifat va katta fayl |
| `out_dir` | `victus-out` | natija papkasi |

Boshqa buyruqlar: `history` oxirgi montajlarni, `review` yig'ilgan kuzatuvlarni ko'rsatadi.

## Chegaralar

Skript jimlikka qarab kesadi, mazmunga qarab emas. "Kirish qismini olib tashla" yoki "eng qiziq joyini ajrat" kabi mazmunli so'rovlarda avval vaqt oralig'ini aniqlang (foydalanuvchidan so'rang yoki subtitrdan toping), bo'lakni `ffmpeg -ss ... -to ...` bilan ajrating, keyin shu bo'lakni `run` ga bering. Musiqa qo'shish, effektlar va ijtimoiy tarmoqqa yuklash bu skillga kirmaydi.
