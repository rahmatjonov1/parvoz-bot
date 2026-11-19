"""
AI Teacher — arzon Flash-Lite modeli: Writing, Reading, Speaking baholash, Grammar, Vocabulary,
o'quv reja va natijalar tahlili. Barcha javoblar strukturali JSON (yoki markdown matn).
"""
import json
import random
import re
from datetime import datetime

from google.genai import types

from .router import AIError, cache_key, cached, generate

DAY = 86400


# ---------------- past daraja ----------------
def _to_contents(prompt):
    if isinstance(prompt, list) and prompt and isinstance(prompt[0], dict) and "role" in prompt[0]:
        # [{"role": "user"/"assistant", "content": str}]
        return [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in prompt]
    return prompt


async def chat(prompt, system: str = "", model: str | None = None, max_tokens: int = 1500) -> str:
    cfg = types.GenerateContentConfig(max_output_tokens=max_tokens * 3,
                                      system_instruction=system or None, temperature=0.8)
    r = await generate(_to_contents(prompt), cfg, primary=model != "fast")
    return r.text or ""


def _parse_json(txt: str) -> dict:
    mt = re.search(r"\{[\s\S]*\}", txt or "")
    try:
        return json.loads(mt.group(0)) if mt else {}
    except json.JSONDecodeError:
        return {}


async def ask_json(prompt, model: str | None = None, max_tokens: int = 2000, temperature: float = 0.7) -> dict:
    """model="fast" → zaxira (yengilroq) modeldan boshlaydi."""
    cfg = types.GenerateContentConfig(max_output_tokens=max_tokens * 3, temperature=temperature,
                                      response_mime_type="application/json")
    contents = prompt + "\n\nReturn ONLY valid JSON." if isinstance(prompt, str) else prompt
    r = await generate(contents, cfg, primary=model != "fast")
    return _parse_json(r.text)


async def transcribe(audio: bytes, mime: str) -> str:
    r = await generate([
        types.Part.from_bytes(data=audio, mime_type=mime),
        "Transcribe this speech exactly as spoken (verbatim, keep the speaker's mistakes, "
        "do not correct grammar). It may be English or Uzbek. Return only the transcript.",
    ], types.GenerateContentConfig(temperature=0), task="transcribe", primary=False)
    return (r.text or "").strip()


def _num(v, default=None):
    try:
        x = float(v)
        return x if 0 <= x <= 9 else default
    except (TypeError, ValueError):
        return default


def _need(d: dict, *keys):
    if not all(d.get(k) for k in keys):
        raise AIError("AI javobi to'liq kelmadi, qayta urinib ko'ring.")


def _mistakes(r: dict, n: int) -> list[dict]:
    return [{"wrong": str(m.get("wrong", "")), "right": str(m.get("right", "")), "why_uz": str(m.get("why_uz", ""))}
            for m in r.get("mistakes", []) if isinstance(m, dict)][:n]


# ---------------- AI Ustoz ----------------
SYS_TUTOR = """You are "Parvoz Ustoz", a warm, encouraging, expert IELTS teacher for Uzbek-speaking students, chatting on Telegram.
- If the student writes in Uzbek, explain in clear Uzbek (Latin script) with English examples.
- If the student writes in English or wants conversation practice, reply in natural English, keep the conversation going with a follow-up question, then add a line "✏️ Tuzatish:" listing their grammar/vocabulary mistakes in Uzbek (skip if none).
- Be concise (under 170 words unless asked for detail). Use "- " bullets and **bold** only; no tables."""


async def tutor(history: list[dict], cefr: str | None = None) -> str:
    """history: [{"role": "user"|"assistant", "content": str}], oxirgisi user."""
    sys = SYS_TUTOR + (f"\n- The student's estimated level is CEFR {cefr}: adapt vocabulary and explanations to it." if cefr else "")
    return await chat(history, system=sys, max_tokens=900)


# ---------------- Speaking ----------------
async def speaking_question(part: int) -> dict:
    seed = random.randint(1, 10**6)
    prompts = {
        1: f'Create a realistic IELTS Speaking Part 1 set on a random everyday topic (seed {seed}). JSON: {{"topic":string,"questions":[3 short questions]}}',
        2: f'Create a realistic IELTS Speaking Part 2 cue card on a random topic (seed {seed}). JSON: {{"topic":"Describe ...","points":["You should say: ...", 3-4 bullet strings]}}',
        3: f'Create a realistic IELTS Speaking Part 3 discussion set on a random abstract topic (seed {seed}). JSON: {{"topic":string,"questions":[3 discussion questions]}}',
    }
    d = await ask_json(prompts[part], model="fast", max_tokens=600)
    _need(d, "topic")
    return {"part": part, "topic": str(d["topic"]),
            "questions": [str(q) for q in d.get("questions", [])][:6],
            "points": [str(p) for p in d.get("points", [])][:6]}


SPEAKING_JSON = ('{"overall":number,"fc":number,"lr":number,"gra":number,%s"feedback_uz":"3-4 sentences in Uzbek (Latin)",'
                 '"mistakes":[{"wrong":"...","right":"...","why_uz":"..."}] (max 5),%s"better_answer":"model Band 8 answer, 80-130 words"}')


def _speaking_result(r: dict, with_pron: bool) -> dict:
    overall = _num(r.get("overall"))
    if overall is None:
        raise AIError("AI baho bera olmadi, qayta urinib ko'ring.")
    crit = [["Fluency & Coherence", _num(r.get("fc"))], ["Lexical Resource", _num(r.get("lr"))],
            ["Grammar", _num(r.get("gra"))]]
    if with_pron:
        crit.append(["Pronunciation (taxminiy)", _num(r.get("pron"))])
    return {"overall": overall, "criteria": crit,
            "feedback_uz": str(r.get("feedback_uz", "")),
            "mistakes": _mistakes(r, 5),
            "pronunciation": [{"word": str(p.get("word", "")), "tip_uz": str(p.get("tip_uz", ""))}
                              for p in r.get("pronunciation", []) if isinstance(p, dict)][:5] if with_pron else [],
            "better_answer": str(r.get("better_answer", ""))}


async def speaking_eval(part: int, topic: str, items: list[str], answer: str) -> dict:
    q = topic + " | " + "; ".join(items)
    r = await ask_json(f"""You are a strict, fair IELTS Speaking examiner. Part {part}. Questions: {q}
Candidate's answer (transcribed speech, ignore punctuation): \"\"\"{answer}\"\"\"
Score with official IELTS band descriptors (0-9, half bands). Pronunciation cannot be judged from text; do not score it.
JSON: {SPEAKING_JSON % ("", "")}""")
    return _speaking_result(r, False)


async def speaking_eval_live(part: int, turns: list[dict], audio_wav: bytes | None) -> dict:
    """Jonli suhbatdan keyin baho. turns: [{"role":"examiner"|"student","text":str}].
    audio_wav (talabaning o'z ovozi, ixtiyoriy) bo'lsa — talaffuz ham taxminiy baholanadi."""
    script = "\n".join(f'{"EXAMINER" if t["role"] == "examiner" else "CANDIDATE"}: {t["text"]}' for t in turns)
    with_pron = bool(audio_wav)
    pron = ('"pron":number (from the audio),' if with_pron else "",
            '"pronunciation":[{"word":"mispronounced word","tip_uz":"how to say it, in Uzbek"}] (max 5, from the audio),' if with_pron else "")
    prompt = f"""You are a strict, fair IELTS Speaking examiner. This was a live Part {part or "1-3 mock"} speaking test.
Transcript (automatic speech recognition, may contain recognition errors):
{script}
{"The attached audio is the candidate's own voice from this test: use it to judge pronunciation and fluency." if with_pron else "Pronunciation cannot be judged from text; do not score it."}
Score the CANDIDATE with official IELTS band descriptors (0-9, half bands).
JSON: {SPEAKING_JSON % pron}"""
    contents = [types.Part.from_bytes(data=audio_wav, mime_type="audio/wav"), prompt] if with_pron else prompt
    r = await ask_json(contents, max_tokens=2000, temperature=0.3)
    return _speaking_result(r, with_pron)


# ---------------- Writing ----------------
async def writing_task(task: int) -> dict:
    seed = random.randint(1, 10**6)
    p = (f'Write one realistic IELTS Writing Task 2 question on a random topic (seed {seed}); vary the type. JSON: {{"prompt":"full question incl. final instruction"}}'
         if task == 2 else
         f'Write one realistic IELTS Academic Writing Task 1 question (seed {seed}). No image can be shown, so include the data as a compact plain-text table. JSON: {{"prompt":"full task text with the data table"}}')
    d = await ask_json(p, model="fast", max_tokens=800)
    _need(d, "prompt")
    return {"task": task, "prompt": str(d["prompt"])}


async def writing_eval(task: int, prompt: str, essay: str) -> dict:
    n = len(essay.split())
    r = await ask_json(f"""You are an experienced, strict IELTS Writing examiner. Task {task}.
Question: \"\"\"{prompt}\"\"\"
Essay ({n} words): \"\"\"{essay}\"\"\"
Score with official band descriptors (0-9, half bands); penalize under-length ({250 if task == 2 else 150} words).
JSON: {{"overall":number,"tr":number,"cc":number,"lr":number,"gra":number,"feedback_uz":"4-5 sentences in Uzbek (Latin)","mistakes":[{{"wrong":"exact phrase","right":"corrected","why_uz":"short reason"}}] (up to 7),"tips_uz":["3 concrete tips in Uzbek"],"improved_intro":"first paragraph rewritten at Band 8"}}""",
                       max_tokens=2500, temperature=0.3)
    overall = _num(r.get("overall"))
    if overall is None:
        raise AIError("AI baho bera olmadi, qayta urinib ko'ring.")
    c1 = "Task Response" if task == 2 else "Task Achievement"
    return {"overall": overall, "words": n,
            "criteria": [[c1, _num(r.get("tr"))], ["Coherence & Cohesion", _num(r.get("cc"))],
                         ["Lexical Resource", _num(r.get("lr"))], ["Grammar", _num(r.get("gra"))]],
            "feedback_uz": str(r.get("feedback_uz", "")),
            "mistakes": _mistakes(r, 7),
            "tips_uz": [str(t) for t in r.get("tips_uz", [])][:5],
            "improved_intro": str(r.get("improved_intro", ""))}


# ---------------- test savollari (Reading va Listening uchun umumiy) ----------------
def clean_questions(raw) -> list[dict]:
    qs = []
    for q in raw if isinstance(raw, list) else []:
        try:
            opts = [str(o) for o in q["options"]][:10]
            ans = int(q["answer"])
            if q.get("q") and len(opts) >= 2 and 0 <= ans < len(opts):
                qs.append({"q": str(q["q"]), "options": opts, "answer": ans, "explain_uz": str(q.get("explain_uz", ""))})
        except (KeyError, TypeError, ValueError):
            continue
    return qs


# ---------------- Reading ----------------
async def reading_test(level: str) -> dict:
    d = await ask_json(f"""Create an original IELTS Academic Reading practice passage on a random academic topic, for Band {level} students, 330-420 words, paragraphs labelled A, B, C...
Then 6 questions: 3 multiple choice (4 options, each option under 90 characters) and 3 True/False/Not Given (options exactly ["TRUE","FALSE","NOT GIVEN"]). Each question under 250 characters.
JSON: {{"title":string,"passage":string (paragraphs separated by \\n\\n),"questions":[{{"q":string,"options":[strings],"answer":index,"explain_uz":"Uzbek explanation under 180 characters"}}]}}""", max_tokens=3000)
    _need(d, "title", "passage", "questions")
    qs = clean_questions(d["questions"])
    if not qs:
        raise AIError("AI savollarni to'g'ri tuzmadi, qayta urinib ko'ring.")
    return {"title": str(d["title"]), "passage": str(d["passage"]), "questions": qs}


# ---------------- Lug'at ----------------
async def vocab(topic: str, cefr: str | None = None) -> list[dict]:
    lvl = f"for a CEFR {cefr} student aiming at IELTS 7" if cefr else "IELTS Band 7+"

    async def make():
        d = await ask_json(f'Give 8 useful vocabulary items ({lvl}) for the topic "{topic}". JSON: {{"words":[{{"word":string,"pos":string,"uz":"Uzbek translation (Latin)","example":"IELTS-style example sentence"}}]}}',
                           model="fast", max_tokens=1200)
        words = [{"word": str(w["word"]), "pos": str(w.get("pos", "")), "uz": str(w.get("uz", "")),
                  "example": str(w.get("example", ""))}
                 for w in d.get("words", []) if isinstance(w, dict) and w.get("word")]
        if not words:
            raise AIError("AI so'z topa olmadi, boshqa mavzu yozib ko'ring.")
        return words
    # bir xil mavzu+daraja 1 kun keshda: bir nechta o'quvchi so'rasa ham 1 ta chaqiruv
    return await cached(cache_key("vocab", topic.lower().strip(), cefr), DAY, make)


# ---------------- Grammar ----------------
async def grammar_lesson(topic: str, cefr: str) -> dict:
    async def make():
        d = await ask_json(f"""You are an expert English grammar teacher for Uzbek-speaking IELTS students. CEFR level: {cefr}.
Teach the grammar topic "{topic}" briefly and clearly. Explanations in Uzbek (Latin script), examples in English, IELTS-relevant.
JSON: {{"title":"topic name in English","explain_uz":"3-5 sentence explanation in Uzbek",
"rules":[{{"rule_uz":"rule in Uzbek","example":"English example"}}] (3-5),
"mistakes":[{{"wrong":"typical Uzbek learners' mistake","right":"corrected","why_uz":"short reason"}}] (3),
"exercises":[{{"q":"sentence with ___ gap or a question","options":[4 strings],"answer":index,"explain_uz":"short Uzbek explanation"}}] (5)}}""",
                           max_tokens=2200, temperature=0.4)
        _need(d, "title", "explain_uz")
        ex = clean_questions(d.get("exercises"))
        if not ex:
            raise AIError("AI mashqlarni tuza olmadi, qayta urinib ko'ring.")
        return {"title": str(d["title"]), "explain_uz": str(d["explain_uz"]),
                "rules": [{"rule_uz": str(r.get("rule_uz", "")), "example": str(r.get("example", ""))}
                          for r in d.get("rules", []) if isinstance(r, dict)][:6],
                "mistakes": _mistakes(d, 4), "exercises": ex[:6]}
    return await cached(cache_key("grammar", topic.lower().strip(), cefr), 7 * DAY, make)


# ---------------- O'qish rejasi va tahlil ----------------
async def study_plan(text: str, cefr: str | None = None) -> str:
    lvl = f" Their recent results suggest CEFR {cefr}." if cefr else ""
    return await chat(f"""You are an expert IELTS coach. The student says: "{text}" (current band, target band, exam date, hours per day, weakest skill).{lvl} Today is {datetime.now():%Y-%m-%d}.
Write a personal study plan in Uzbek (Latin script): 1) realistic assessment, 2) week-by-week plan (group weeks if long), 3) sample daily schedule, 4) which app sections to use daily (AI Ustoz, Jonli Speaking, Writing, Reading, Listening, Grammatika, Lug'at), 5) 3 tips for the weakest skill. Use "# " headings, "- " bullets, **bold**. Under 420 words.""", max_tokens=1800)


async def progress_advice(summary: dict, history: list[dict], cefr: str, target: float | None) -> str:
    """O'quvchi natijalarini tahlil qilib, keyingi qadamlarni beradi (o'zbekcha markdown)."""
    hist = [{"type": h["type"], "score": h["score"], "correct": h.get("correct"), "total": h.get("total"),
             "date": h["at"][:10]} for h in history[-30:]]
    return await chat(f"""You are a caring, data-driven IELTS teacher. Analyse this Uzbek student's results.
Estimated level: CEFR {cefr}. Target band: {target or "not set"}.
Summary: {json.dumps(summary, ensure_ascii=False)}
Recent results (oldest→newest): {json.dumps(hist, ensure_ascii=False)}
Write in Uzbek (Latin script): # Holat (2-3 sentences: strengths, weaknesses, trend), # Keyingi 7 kun (5 concrete daily actions using app sections), # Diqqat (1 key risk). Use "- " bullets, **bold**. Under 230 words. If there is little data, say so and suggest first steps.""",
                      max_tokens=1000)
