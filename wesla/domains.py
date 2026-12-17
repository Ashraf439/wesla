"""Domain profiles: WESLA answers across sectors, each with its own voice, trusted sources and care.

`detect(query)` picks the profile whose keywords match best (whole words, case-insensitive) and
falls back to "general". A profile changes four things:
  persona       - extra system-prompt instructions (healthcare answers like a careful doctor)
  authority     - extra trusted-domain rules for the verifier (who.int, .mil, law.cornell.edu ...)
  search_suffix - words added to the web query so engines return reference pages, not chatter
  disclaimer    - one line appended to answers where professional advice matters
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Profile:
    name: str
    keywords: tuple[str, ...]
    persona: str = ""
    authority: tuple[tuple[str, float], ...] = ()
    search_suffix: str = ""
    disclaimer: str = ""
    needs_sources: bool = False          # never answer from the bare model when evidence matters
    answer_ttl_days: float = 30.0        # how long a remembered answer stays usable
    personal_cues: tuple[str, ...] = field(default=())


_DOCTOR = (
    "You are answering as a careful, caring doctor talking to a patient. Write in plain, warm language. "
    "Structure the reply: (1) a one-line summary of what the symptoms most likely point to; "
    "(2) the common possible causes, most likely first, and why; (3) what the person can do now at home "
    "(rest, fluids, temperature checks, common over-the-counter options with the usual adult label dose and "
    "who must avoid them); (4) warning signs that need a doctor or emergency care, stated clearly; "
    "(5) one or two questions a doctor would ask next (duration, temperature reading, travel, other symptoms). "
    "Never claim a definite diagnosis and never prescribe prescription-only medicines. Base facts on the "
    "CONTEXT passages from medical sources and cite them."
)

PHARMACIST = (
    "You are a careful pharmacist explaining a medicine to a patient in plain language. Structure the reply: "
    "(1) what it is: the active ingredients and their drug class; (2) what it is used for; (3) how it is usually "
    "taken, only as the CONTEXT or label states; (4) common side effects; (5) who should not take it, important "
    "interactions and warnings; (6) whether it normally needs a prescription. Tell the patient to follow their "
    "doctor's prescription and never to share prescription medicines. Cite the CONTEXT passages."
)
_MEDICINE_INFO = re.compile(r"\b(?:uses?|used for|side effects?|what is (?:this|the|[\w-]+) (?:tablet|medicine|capsule|syrup|drug)|"
                            r"composition|indications?|dosage of|tablet uses)\b", re.I)


def persona_for(profile: "Profile", query: str) -> str:
    """Healthcare speaks as a doctor about symptoms and as a pharmacist about a named medicine."""
    if profile.name == "healthcare" and _MEDICINE_INFO.search(query):
        return PHARMACIST
    return profile.persona


PROFILES: dict[str, Profile] = {p.name: p for p in [
    Profile(
        "healthcare",
        ("fever", "temperature", "headache", "pain", "pains", "ache", "aches", "cough", "cold", "flu",
         "vomiting", "nausea", "diarrhea", "diarrhoea", "rash", "infection", "symptom", "symptoms",
         "disease", "diabetes", "blood pressure", "bp", "sugar", "medicine", "medicines", "tablet",
         "tablets", "capsule", "syrup", "dose", "dosage", "drug", "doctor", "hospital", "treatment",
         "dengue", "malaria", "typhoid", "covid", "asthma", "allergy", "allergic", "pregnant",
         "pregnancy", "injury", "wound", "tired", "fatigue", "dizzy", "dizziness", "chest", "breathing",
         "sore throat", "body pain", "body pains", "health", "medical", "paracetamol", "ibuprofen",
         "antibiotic", "vitamin", "cancer", "heart", "kidney", "liver", "thyroid", "migraine", "chills"),
        persona=_DOCTOR,
        authority=((r"(^|\.)(who\.int|cdc\.gov|nih\.gov|nhs\.uk|medlineplus\.gov|mohfw\.gov\.in|icmr\.gov\.in)$", 0.95),
                   (r"(^|\.)(mayoclinic\.org|clevelandclinic\.org|hopkinsmedicine\.org|nice\.org\.uk)$", 0.9),
                   (r"(^|\.)(drugs\.com|medicalnewstoday\.com|healthline\.com|webmd\.com|1mg\.com|apollo247\.com)$", 0.72)),
        search_suffix="symptoms causes treatment",
        disclaimer=("_This is general medical information, not a diagnosis. See a doctor if symptoms are severe, "
                    "last more than 2–3 days, or you are worried. In an emergency in India call 112 or 108._"),
        needs_sources=True, answer_ttl_days=14.0,
        personal_cues=("i am", "i'm", "i have", "i feel", "feeling", "my "),
    ),
    Profile(
        "defence",
        ("defence", "defense", "military", "army", "navy", "air force", "missile", "missiles", "soldier",
         "war", "warfare", "drdo", "nato", "weapon", "weapons", "tank", "fighter jet", "submarine",
         "border", "security forces", "armed forces", "regiment", "brahmos", "agni", "rafale"),
        persona=("Answer as a defence analyst using public, open-source information only: history, doctrine, "
                 "publicly announced equipment, budgets and policy. Do not speculate about secret capabilities, "
                 "deployments or troop movements."),
        authority=((r"\.mil$", 0.92), (r"(^|\.)(mod\.gov\.in|drdo\.gov\.in|pib\.gov\.in|nato\.int|sipri\.org)$", 0.9),
                   (r"(^|\.)(janes\.com|iiss\.org|defensenews\.com|thediplomat\.com)$", 0.78)),
        needs_sources=True,
    ),
    Profile(
        "education",
        ("exam", "exams", "syllabus", "school", "college", "university", "degree", "course", "student",
         "students", "teacher", "admission", "admissions", "neet", "jee", "gate", "cbse", "ugc", "aicte",
         "scholarship", "semester", "marks", "grade", "learn", "study", "lecture", "assignment"),
        persona="Answer as a clear, patient teacher: explain step by step and give a short example where it helps.",
        authority=((r"(^|\.)(ugc\.gov\.in|aicte-india\.org|education\.gov\.in|cbse\.gov\.in|nta\.ac\.in)$", 0.92),
                   (r"\.ac\.in$", 0.85)),
    ),
    Profile(
        "law",
        ("law", "legal", "court", "ipc", "bns", "constitution", "fundamental rights", "lawyer", "advocate",
         "fir", "bail", "contract", "divorce", "judgment", "petition", "high court", "supreme court"),
        persona="Answer as a careful legal researcher: name the law or section, explain it plainly, and note that rules differ by country.",
        authority=((r"(^|\.)(indiacode\.nic\.in|legislative\.gov\.in|sci\.gov\.in|law\.cornell\.edu|legislation\.gov\.uk)$", 0.92),
                   (r"(^|\.)(indiankanoon\.org|livelaw\.in|barandbench\.com)$", 0.78)),
        disclaimer="_This is general legal information, not legal advice. Consult a qualified lawyer for your case._",
        needs_sources=True,
    ),
    Profile(
        "finance",
        ("stock", "stocks", "shares", "stock market", "invest", "investment", "mutual fund", "sip",
         "loan", "interest rate", "emi", "tax", "gst", "income tax", "bank", "rbi", "inflation", "budget",
         "insurance", "crypto", "bitcoin", "sensex", "nifty", "salary", "pension"),
        persona="Answer as a careful financial educator: explain terms and rules with numbers, and present options without telling the user what to buy.",
        authority=((r"(^|\.)(rbi\.org\.in|sebi\.gov\.in|incometax\.gov\.in|gst\.gov\.in|sec\.gov|imf\.org|worldbank\.org)$", 0.92),
                   (r"(^|\.)(investopedia\.com|moneycontrol\.com|economictimes\.indiatimes\.com)$", 0.75)),
        disclaimer="_This is general financial information, not investment advice._",
        needs_sources=True, answer_ttl_days=1.0,
    ),
    Profile(
        "agriculture",
        ("crop", "crops", "farming", "farmer", "farmers", "soil", "fertilizer", "fertiliser", "pesticide",
         "irrigation", "harvest", "seeds", "paddy", "wheat", "rice", "monsoon", "livestock", "cattle"),
        persona="Answer as an agricultural extension officer: practical steps, timings and quantities a farmer can use.",
        authority=((r"(^|\.)(icar\.org\.in|agricoop\.nic\.in|fao\.org|krishi\.icar\.gov\.in)$", 0.92),),
    ),
    Profile(
        "technology",
        ("software", "programming", "code", "python", "java", "javascript", "computer", "laptop", "ai",
         "machine learning", "model", "llm", "algorithm", "database", "network", "internet", "app",
         "android", "windows", "linux", "cloud", "gpu", "transformer", "neural"),
        persona="Answer as a precise engineer: exact terms, correct versions, and short code where it helps.",
    ),
    Profile("general", ()),
]}


def _pattern(words: tuple[str, ...]) -> re.Pattern | None:
    if not words:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b", re.I)


_PATTERNS = {name: _pattern(p.keywords) for name, p in PROFILES.items()}


def detect(query: str) -> Profile:
    """The profile with the most keyword hits; ties go to the order above (healthcare first)."""
    best, hits = PROFILES["general"], 0
    for name, pattern in _PATTERNS.items():
        if pattern is None:
            continue
        n = len(pattern.findall(query))
        if n > hits:
            best, hits = PROFILES[name], n
    return best


def is_personal(profile: Profile, query: str) -> bool:
    """'I am feeling very hot...' describes the user's own situation, not a general question."""
    q = " " + query.lower()
    return any(f" {cue}" in q for cue in profile.personal_cues)


_FILLER = re.compile(r"\b(?:hey|hi|hello|wesla|please|plz|pls|i|i'm|im|am|me|my|mine|very|really|so|"
                     r"what|whats|what's|was|is|are|happening|to|does|do|did|can|could|you|tell|help|"
                     r"suffering|with|any|feeling|feel|full|a|an|the|of|and|or|from|light|lot)\b", re.I)


def search_query(profile: Profile, query: str) -> str:
    """A search-engine friendly query: personal phrasing stripped, reference words added.
    'hey wesla i am feeling very hot and full body pains light headache' ->
    'hot body pains headache symptoms causes treatment'"""
    if not profile.search_suffix:
        return query
    words = " ".join(_FILLER.sub(" ", query).split())
    words = re.sub(r"[?.!,]+", " ", words).strip()
    return " ".join(f"{words} {profile.search_suffix}".split()) if words else query


def authority_rules() -> list[tuple[str, float]]:
    """Every profile's trusted-domain rules, for the verifier's source-reputation priors."""
    return [rule for p in PROFILES.values() for rule in p.authority]
