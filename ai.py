"""Gemini: ovozni tahlil qilish, test tuzish, namunani ovozga aylantirish."""
import asyncio
import io
import logging
import os
import random
import wave
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
TTS_MODEL = os.getenv("TTS_MODEL", "gemini-3.8-flash-tts")
TTS_VOICE = os.getenv("TTS_VOICE", "Kore")
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


class Err(BaseModel):
    type: Literal["nahw", "sarf", "irob", "talaffuz", "lugat"]
    wrong: str = Field(description="Foydalanuvchi aytgan xato shakl (arabcha)")
    right: str = Field(description="To'g'ri shakl (arabcha, harakatlar bilan)")
    rule: str = Field(description="Qoida nomi, o'zbekcha, qisqa")
    explanation: str = Field(description="Nega xato ekani, o'zbekcha, 1-2 gap")
    example: str = Field(description="Bitta qisqa arabcha misol va o'zbekcha tarjimasi")


class Scores(BaseModel):
    nahw: int = Field(description="0-100")
    sarf: int = Field(description="0-100")
    irob: int = Field(description="0-100")
    talaffuz: int | None = Field(default=None, description="0-100; matn tekshiruvida null")
    ravonlik: int | None = Field(default=None, description="0-100; matn tekshiruvida null")


class Analysis(BaseModel):
    is_arabic: bool
    transcript: str = Field(description="Eshitilgan nutq aynan, o'zgartirmasdan")
    corrected: str = Field(description="To'g'rilangan variant, to'liq harakatlar bilan")
    translation: str = Field(description="O'zbekcha tarjima")
    summary: str = Field(description="1-2 gapli o'zbekcha umumiy baho va maslahat")
    scores: Scores
    errors: list[Err]
    model_answer: str = Field(description="Namunaviy arabcha javob, 3-6 gap, harakatlar bilan")


SYSTEM = """Sen arab tili (fusha) grammatikasi o'qituvchisisan. Audioni tingla va tahlilni o'zbek tilida (lotin) yoz.
Qoidalar:
- transcript: eshitganingni aynan yoz, xatoni yozishda o'zing to'g'rilama.
- Nahv, sarf, i'rob (oxirgi harakatlar), talaffuz va lug'at xatolarini top.
- Gap oxiridagi to'xtash (vaqf) tufayli harakat tushishi xato emas.
- Aniq eshitilmagan joyni xato dema. Xato bo'lmasa errors bo'sh bo'lsin, xato o'ylab topma.
- Har xato uchun bitta yozuv; bir xil xatoni takrorlama.
- scores: 0-100, adolatli va izchil baho ber.
- Audio arabcha bo'lmasa yoki bo'sh bo'lsa is_arabic=false va qolganlarini bo'sh/0 qoldir.
- model_answer: vazifa berilgan bo'lsa shu vazifaga namunaviy javob; bo'lmasa foydalanuvchi fikrining yaxshilangan varianti.
- Vazifa berilgan bo'lsa, summary'da javob vazifaga mosligini ham qisqa baholagin."""


async def analyze(audio: bytes, task: str | None = None, mime: str = "audio/ogg") -> Analysis:
    contents = []
    if task:
        contents.append(f"Foydalanuvchi shu vazifaga javob bermoqda: {task}")
    contents.append(types.Part.from_bytes(data=audio, mime_type=mime))
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM, response_mime_type="application/json", response_schema=Analysis,
        thinking_config=types.ThinkingConfig(thinking_level="low"))
    last = None
    for i in range(2):
        try:
            r = await client.aio.models.generate_content(model=MODEL, contents=contents, config=cfg)
            return Analysis.model_validate_json(r.text)
        except Exception as e:  # tarmoq/limit/format xatosi: bir marta qayta urinamiz
            last = e
            logging.warning("analyze urinish %s: %s", i + 1, e)
            await asyncio.sleep(2)
    raise last


class QItem(BaseModel):
    mistake_id: int
    question: str = Field(description="O'zbekcha ko'rsatma + arabcha gap (to'g'ri shaklni tanlash uchun)")
    options: list[str] = Field(description="Aynan 4 ta arabcha variant")
    answer: int = Field(description="To'g'ri variant indeksi, 0-3")
    explanation: str = Field(description="O'zbekcha qisqa izoh")


class Quiz(BaseModel):
    questions: list[QItem]


async def make_quiz(rows: list[dict]) -> list[dict]:
    lines = "\n".join(f"id={r['id']} | tur={r['type']} | xato={r['wrong']} | to'g'ri={r['right']} | qoida={r['rule']}"
                      for r in rows)
    prompt = ("Quyida o'quvchining arabcha xatolari. Har biri uchun bitta ko'p variantli test savol tuz: "
              "xatoni boshqa gap ichiga qo'yib, to'g'ri shaklni tanlashni so'ra. 4 ta variant, bittasi to'g'ri, "
              "qolganlari ishonarli xatolar. mistake_id ni o'zgartirma. Savol va izohlar o'zbekcha.\n" + lines)
    r = await client.aio.models.generate_content(
        model=MODEL, contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=Quiz,
                                           thinking_config=types.ThinkingConfig(thinking_level="low")))
    ids = {x["id"] for x in rows}
    out = []
    for q in Quiz.model_validate_json(r.text).questions:
        if q.mistake_id not in ids or len(q.options) != 4 or not 0 <= q.answer < 4:
            continue
        opts = list(enumerate(q.options))
        random.shuffle(opts)
        out.append({"mistake_id": q.mistake_id, "question": q.question,
                    "options": [o for _, o in opts],
                    "answer": [i for i, (orig, _) in enumerate(opts) if orig == q.answer][0],
                    "explanation": q.explanation})
    return out


def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


async def tts(text: str) -> bytes:
    """Arabcha matnni ovozga aylantiradi, WAV qaytaradi."""
    cfgs = [
        types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=TTS_VOICE)))),
        {"response_modalities": ["AUDIO"], "speech_config": {"voice_config": {"voice": TTS_VOICE}}},
    ]
    last = None
    for cfg in cfgs:
        try:
            r = await client.aio.models.generate_content(model=TTS_MODEL, contents=text, config=cfg)
            data = r.candidates[0].content.parts[0].inline_data.data
            return data if data[:4] == b"RIFF" else pcm_to_wav(data)
        except Exception as e:
            last = e
            logging.warning("tts urinish: %s", e)
    raise last


def wav_to_mp3(wav: bytes) -> bytes | None:
    """Telegram ovozli xabari sifatida yuborish uchun. lameenc yo'q bo'lsa None."""
    try:
        import lameenc
        with wave.open(io.BytesIO(wav)) as w:
            rate, ch, pcm = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
        enc = lameenc.Encoder()
        enc.set_bit_rate(64)
        enc.set_in_sample_rate(rate)
        enc.set_channels(ch)
        enc.set_quality(2)
        return enc.encode(pcm) + enc.flush()
    except Exception as e:
        logging.warning("mp3 yaratilmadi: %s", e)
        return None


# ---------------- matnni tekshirish ----------------
TEXT_SYSTEM = SYSTEM.replace("Audioni tingla", "Foydalanuvchi yozgan arabcha matnni o'qi").replace(
    "- transcript: eshitganingni aynan yoz, xatoni yozishda o'zing to'g'rilama.",
    "- transcript: foydalanuvchi matnini aynan ko'chir. talaffuz va ravonlik: null (matnda baholanmaydi).").replace(
    "- Audio arabcha bo'lmasa yoki bo'sh bo'lsa", "- Matn arabcha bo'lmasa")


async def _json(prompt, schema, system=None, tries=2):
    cfg = types.GenerateContentConfig(
        system_instruction=system, response_mime_type="application/json", response_schema=schema,
        thinking_config=types.ThinkingConfig(thinking_level="low"))
    last = None
    for i in range(tries):
        try:
            r = await client.aio.models.generate_content(model=MODEL, contents=prompt, config=cfg)
            return schema.model_validate_json(r.text)
        except Exception as e:
            last = e
            logging.warning("json urinish %s: %s", i + 1, e)
            await asyncio.sleep(2)
    raise last


async def analyze_text(text: str, task: str | None = None) -> Analysis:
    prompt = (f"Vazifa: {task}\n\n" if task else "") + f"Foydalanuvchi matni:\n{text[:3000]}"
    return await _json(prompt, Analysis, TEXT_SYSTEM)


# ---------------- grammatika testlari ----------------
class ExQ(BaseModel):
    kind: Literal["fill", "irob", "conj"]
    instruction: str = Field(description="O'zbekcha qisqa topshiriq")
    sentence: str = Field(description="Arabcha gap, tushirilgan joyda aynan ___ belgisi bilan")
    options: list[str] = Field(description="Aynan 4 ta arabcha variant (so'z yoki so'z shakli)")
    answer: int = Field(description="To'g'ri variant indeksi 0-3")
    rule: str = Field(description="Qoida nomi, o'zbekcha, qisqa")
    explanation: str = Field(description="O'zbekcha izoh, 1-2 gap")


class Exercises(BaseModel):
    questions: list[ExQ]


async def make_exercises(title: str, hint: str, n: int = 5) -> list[dict]:
    prompt = (f"Arab tili (fusha) grammatikasi mavzusi: {title} ({hint}).\n"
              f"{n} ta ko'p variantli savol tuz, boshlang'ich-o'rta daraja. Turlari aralash: "
              "fill (bo'sh joyni to'ldirish), irob (so'zning to'g'ri oxirgi harakati/shaklini tanlash), "
              "conj (fe'l tuslash) - mavzuga mos keladiganlarini ishlat. "
              "Har savolda gapda aynan bitta ___ bo'lsin, gap to'liq harakatlar bilan. 4 ta variant: bittasi to'g'ri, "
              "qolganlari ishonarli xatolar, hammasi har xil. Faqat bitta to'g'ri javob bo'lsin. "
              "Instruction, rule va explanation o'zbek tilida.")
    out = []
    for q in (await _json(prompt, Exercises)).questions:
        if len(q.options) != 4 or len(set(q.options)) != 4 or not 0 <= q.answer < 4 or "___" not in q.sentence:
            continue
        opts = list(enumerate(q.options))
        random.shuffle(opts)
        out.append({"kind": q.kind, "instruction": q.instruction, "sentence": q.sentence,
                    "options": [o for _, o in opts],
                    "answer": [i for i, (orig, _) in enumerate(opts) if orig == q.answer][0],
                    "rule": q.rule, "explanation": q.explanation})
    return out


# ---------------- 7 kunlik reja ----------------
class FocusItem(BaseModel):
    title: str
    why: str = Field(description="Nega aynan shu mavzu, 1 gap")


class PDay(BaseModel):
    title: str
    lesson: str = Field(description="3-5 gapli qisqa dars + 2 arabcha misol (harakatlar bilan) va tarjima; Markdown yo'q")
    topic: str = Field(description="Mashq mavzusi kaliti")
    prompt: str = Field(description="Gapirish vazifasi: arabcha savol va (o'zbekcha tarjima)")


class Plan(BaseModel):
    title: str
    focus: list[FocusItem]
    days: list[PDay]


async def make_plan(context: str, topics: dict) -> Plan:
    keys = "; ".join(f"{k} = {t}" for k, t in topics.items())
    prompt = (f"Arab tili grammatikasi bo'yicha 7 kunlik o'quv reja tuz (o'zbek tilida).\nKontekst:\n{context}\n\n"
              "Talablar: aynan 7 ta kun; focus - aynan 3 ta yo'nalish. Darslar oddiydan murakkabga, "
              "7-kun takrorlash va umumiy sinov bo'lsin. Har kunning topic maydoni FAQAT shu kalitlardan biri bo'lsin: "
              f"{keys}.")
    p = await _json(prompt, Plan)
    if len(p.days) != 7 or not p.focus:
        raise ValueError("reja 7 kun emas")
    p.focus = p.focus[:3]
    return p


# ---------------- qoidalar kutubxonasi ----------------
async def rule_lesson(rule: str, wrong: str, right: str) -> str:
    prompt = (f"Arab tili grammatika qoidasi: {rule}\nO'quvchi xatosi: {wrong} -> to'g'ri: {right}\n\n"
              "O'zbek tilida qisqa dars yoz (1200 belgidan oshmasin), Markdown belgilarsiz, shu bo'limlar bilan:\n"
              "Qoida: (2-3 gap)\nMisollar: (3 ta arabcha misol harakatlar bilan, har birining tarjimasi)\n"
              "Ko'p uchraydigan xato: (1-2 gap)\nEslab qolish: (1 ta oson usul)")
    r = await client.aio.models.generate_content(
        model=MODEL, contents=prompt,
        config=types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level="low")))
    return r.text.strip()


# ---------------- diktant ----------------
class Dictation(BaseModel):
    sentence: str = Field(description="Arabcha gap, to'liq harakatlar bilan, 5-9 so'z")
    translation: str = Field(description="O'zbekcha tarjima")


DICT_THEMES = ["oila", "maktab", "ovqat", "safar", "ish", "shahar", "ob-havo", "sog'liq", "bozor", "do'stlik", "sport", "kitob"]


async def make_dictation() -> Dictation:
    theme = random.choice(DICT_THEMES)
    prompt = (f"Arab tili (fusha) diktanti uchun bitta oddiy gap yoz. Mavzu: {theme}. Daraja: boshlang'ich-o'rta. "
              "5-9 so'z, to'liq harakatlar (tashkil) bilan, imlosi aniq, ovoz chiqarib o'qishga qulay. "
              "Tinish belgilarisiz yoki bitta nuqta bilan. Tarjimani o'zbek tilida yoz.")
    d = await _json(prompt, Dictation)
    if not d.sentence.strip():
        raise ValueError("bo'sh gap")
    return d


# ---------------- matn o'qish ----------------
class RQ(BaseModel):
    question: str = Field(description="O'zbekcha savol (matn mazmuni bo'yicha)")
    options: list[str] = Field(description="Aynan 3 ta o'zbekcha javob varianti")
    answer: int = Field(description="To'g'ri variant indeksi 0-2")
    explanation: str = Field(description="Matndan qaysi joyga tayanilgani, 1 gap, o'zbekcha")


class Reading(BaseModel):
    title: str = Field(description="Matn sarlavhasi (arabcha)")
    text: str = Field(description="Arabcha matn 50-80 so'z, harakatlar bilan")
    translation: str = Field(description="Matnning o'zbekcha tarjimasi")
    questions: list[RQ]


async def make_reading() -> dict:
    theme = random.choice(DICT_THEMES)
    prompt = (f"Arab tili (fusha) o'qish mashqi: mavzu '{theme}'. Boshlang'ich-o'rta daraja uchun 50-80 so'zli qisqa matn "
              "(harakatlar bilan), uning o'zbekcha tarjimasi va mazmunni tekshiruvchi aynan 4 ta savol. Har savolda 3 variant, "
              "faqat bittasi to'g'ri, javob matndan aniq bilinadigan bo'lsin. Savol va variantlar o'zbek tilida.")
    r = await _json(prompt, Reading)
    qs = []
    for q in r.questions:
        if len(q.options) != 3 or len(set(q.options)) != 3 or not 0 <= q.answer < 3:
            continue
        opts = list(enumerate(q.options))
        random.shuffle(opts)
        qs.append({"question": q.question, "options": [o for _, o in opts],
                   "answer": [i for i, (orig, _) in enumerate(opts) if orig == q.answer][0],
                   "explanation": q.explanation})
    if len(qs) < 2 or not r.text.strip():
        raise ValueError("o'qish mashqi yaroqsiz")
    return {"title": r.title, "text": r.text, "translation": r.translation, "questions": qs}


# ---------------- CEFR: namunaviy javob, rasm ----------------
class ModelAns(BaseModel):
    ar: str = Field(description="Namunaviy arabcha javob (CEFR B1-B2 darajasida, harakatsiz oddiy yozuv), 5-8 gap")
    uz: str = Field(description="Shu javobning o'zbekcha tarjimasi")
    tips: list[str] = Field(description="Yaxshi javob uchun 3 ta qisqa o'zbekcha maslahat")


async def make_model_answer(task: str) -> dict:
    prompt = (f"CEFR Speaking vazifasi: {task}\n\nShu vazifaga 1-2 daqiqalik og'zaki javob uchun namuna yoz: "
              "tabiiy, grammatik to'g'ri, bog'lovchi so'zlar bilan. Tips o'zbekcha.")
    r = await _json(prompt, ModelAns)
    return {"ar": r.ar, "uz": r.uz, "tips": r.tips[:3]}


IMG_MODEL = os.getenv("IMG_MODEL", "gemini-3.8-flash-image")


async def make_image(prompt: str) -> bytes:
    """Oddiy illyustratsiya yaratadi (PNG/JPEG baytlari). Model nomi IMG_MODEL o'zgaruvchisida."""
    cfg = types.GenerateContentConfig(response_modalities=["IMAGE"])
    r = await client.aio.models.generate_content(
        model=IMG_MODEL, config=cfg,
        contents="Simple, friendly flat illustration, no text, no letters, clean background: " + prompt)
    for part in r.candidates[0].content.parts:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return part.inline_data.data
    raise RuntimeError("rasm qaytmadi")


# ---------------- AI suhbatdosh ----------------
class ChatTurn(BaseModel):
    is_arabic: bool = Field(description="Foydalanuvchi arabcha gapirdimi")
    heard: str = Field(description="Foydalanuvchi aytganini aynan arabcha yoz")
    reply: str = Field(description="Suhbatdosh javobi: 1-2 qisqa arabcha gap, savol bilan tugasin")
    reply_uz: str = Field(description="Javobning o'zbekcha tarjimasi")
    tip: str = Field(description="Foydalanuvchi gapidagi eng muhim xato yoki yaxshiroq ifoda haqida bitta qisqa o'zbekcha maslahat; xato bo'lmasa maqtov")
    errors: list[Err] = Field(description="Foydalanuvchi xatolari (bo'lmasa bo'sh ro'yxat)")


CHAT_SYSTEM = """Sen arab tilini (fusha, oddiy so'zlar) o'rganayotgan o'zbek talabasi bilan rolli suhbat olib borasan.
Berilgan vaziyatdagi rolingni saqla. Gaplaring qisqa, A2-B1 darajada, to'liq harakatlar (tashkil) bilan.
Foydalanuvchi aytganiga tabiiy javob ber va suhbatni davom ettiruvchi savol ber.
Tip va errors o'zbek tilida. Foydalanuvchi arabcha gapirmasa is_arabic=false qil."""


async def chat_turn(scenario: str, history: list[tuple[str, str]], audio: bytes | None = None,
                    text: str | None = None, closing: bool = False) -> ChatTurn:
    hist = "\n".join(f"{'Talaba' if w == 'u' else 'Sen'}: {t}" for w, t in history[-12:])
    head = f"Vaziyat va rol: {scenario}\n\nSuhbat tarixi:\n{hist or '(hali yo`q)'}\n\n"
    if closing:
        head += "Bu oxirgi navbat: suhbatni xushmuomalalik bilan yakunla (savol berma).\n"
    contents = [head + "Talabaning yangi gapi:"]
    if audio:
        contents.append(types.Part.from_bytes(data=audio, mime_type="audio/ogg"))
    else:
        contents.append(text or "")
    return await _json(contents, ChatTurn, CHAT_SYSTEM)


class Opening(BaseModel):
    reply: str
    reply_uz: str


async def chat_open(scenario: str) -> Opening:
    return await _json(f"Vaziyat va rol: {scenario}\nSuhbatni sen boshla: 1-2 qisqa arabcha gap (to'liq harakatlar bilan) va savol. "
                       "reply_uz - o'zbekcha tarjima.", Opening, CHAT_SYSTEM)
