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
    talaffuz: int = Field(description="0-100")
    ravonlik: int = Field(description="0-100")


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
