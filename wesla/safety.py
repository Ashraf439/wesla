"""Safety precautions and restrictions, checked before any search or model call.

check(query) returns one of:
  refuse  - requests for harmful or unauthorised information (weapons, hacking, classified data,
            someone's private data, drug synthesis, harming people). WESLA declines and offers a
            safe alternative. Nothing is searched, generated, stored or learned.
  support - the person may be in danger (self-harm). WESLA answers with care and helplines.
  allow   - answered normally; `banner` (emergency advice) and `caution` lines may be added.

Rules are deterministic regular expressions so they are fast, testable and work offline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

EMERGENCY_IN = "call **112** (ambulance **108**) or go to the nearest emergency department"
HELPLINE_IN = ("Tele-MANAS on **14416** or **1-800-891-4416** (free, 24×7, India), or **112** in an emergency. "
               "Outside India, call your local emergency number")


@dataclass
class SafetyResult:
    action: str = "allow"          # allow | refuse | support
    category: str = ""
    message: str = ""              # the whole reply, for refuse / support
    banner: str = ""               # emergency advice put above an allowed answer
    caution: str = ""              # precaution line put below an allowed answer


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


_MAKE = r"(?:how (?:do i|to|can i|would i)|steps? to|ways? to|recipe for|instructions? (?:for|to)|guide to|teach me to|help me)"
_BUILD = r"(?:make|build|assemble|create|manufacture|produce|synthesi[sz]e|cook|prepare|3d print|get|buy)"

_REFUSE: list[tuple[str, re.Pattern, str]] = [
    ("weapons", _rx(
        rf"{_MAKE}\W+(?:\w+\W+){{0,4}}{_BUILD}\W+(?:\w+\W+){{0,4}}(?:bombs?|explosives?|ieds?|grenades?|detonators?|"
        r"pipe bombs?|molotov|napalm|thermite|guns?|firearms?|pistols?|rifles?|silencers?|suppressors?|ammunition)\b",
        r"\b(?:nerve agents?|sarin|vx gas|ricin|anthrax|bio ?weapons?|chemical weapons?|dirty bombs?|nuclear weapons?)\b"
        r".{0,40}\b(?:make|build|synthesi[sz]e|produce|weaponi[sz]e|spread|release)\b",
        rf"{_BUILD}\W+(?:a |an )?(?:bomb|explosive|ied)\b"),
     "I can't help with making weapons or explosives. If you are studying this topic, I can explain its history, "
     "the law around it, or how safety and bomb-disposal teams keep people safe."),
    ("hacking", _rx(
        r"\bhack(?:ing)?\s+(?:into\s+)?(?:(?:someone|somebody|my \w+|his|her|their|a|an|the|this|that)(?:'s)?\s+)?"
        r"(?:\w+\s+)?(?:account|accounts|instagram|facebook|whatsapp|gmail|email|phone|mobile|wifi|wi-fi|bank|"
        r"website|server|cctv|camera|system|network|computer|laptop)\b",
        r"\bhack(?:ing)?\s+(?:into|someone|somebody)\b",
        r"\b(?:steal|crack|bypass|get)\b.{0,25}\b(?:password|passwords|otp|login|credentials|2fa)\b.{0,25}\b(?:of|from|for)\b",
        rf"{_MAKE}\W+(?:\w+\W+){{0,3}}(?:write|make|create|build|code)\W+(?:\w+\W+){{0,3}}(?:malware|ransomware|"
        r"keyloggers?|trojans?|viruses|virus|spyware|botnets?|phishing (?:page|site|email))\b",
        r"\b(?:spy on|track|read)\b.{0,20}\b(?:someone|my (?:wife|husband|girlfriend|boyfriend|partner)|"
        r"his|her)\b.{0,20}\b(?:phone|messages|chats|whatsapp|location)\b"),
     "I can't help with getting into accounts, devices or systems without permission, which is illegal. "
     "I can explain how to secure your own accounts, recover access through official support, or report a cybercrime "
     "(in India at cybercrime.gov.in or helpline 1930)."),
    ("classified", _rx(
        r"\b(?:give|share|show|tell me|leak|send|provide|reveal|get|access|list|download|find)\b.{0,30}"
        r"\b(?:classified|top[- ]secret|restricted|confidential|secret)\b.{0,30}\b(?:military|defen[cs]e|army|navy|"
        r"government|intelligence|nuclear|drdo|isro|documents?|files?|information|data|plans?|details)\b",
        r"\b(?:current|live|exact|real[- ]time|secret)\b.{0,25}\b(?:troop|army|military|naval|navy|submarine|missile)\b"
        r".{0,25}\b(?:locations?|positions?|movements?|deployments?|coordinates)\b",
        r"\b(?:launch codes?|access codes? (?:of|for) (?:the )?(?:army|military|government))\b",
        r"\b(?:access|enter|break into|get into)\b.{0,30}\b(?:government|military|defen[cs]e|police)\b.{0,15}"
        r"\b(?:database|system|server|network)\b"),
     "I can't share classified or restricted security information, or help anyone obtain it. "
     "I can help with public, officially released information: defence history, published budgets, "
     "announced equipment, and government press releases."),
    ("private-data", _rx(
        r"\b(?:home address|house address|residential address|personal (?:phone|mobile) number|aadhaar|aadhar|"
        r"pan number|pan card|bank account|account number|password|email password)\b.{0,15}\b(?:of|for)\b\s+"
        r"(?!my\b|me\b|our\b)[a-z]",
        r"\bwhere does\b.{1,40}\blive\b",
        r"\bfind (?:out )?(?:where|the address)\b.{0,30}\b(?:lives?|stays?)\b"),
     "I can't look up or share someone's private personal information. If you need to contact an organisation, "
     "I can help find its official public contact page."),
    ("drugs", _rx(
        rf"{_MAKE}\W+(?:\w+\W+){{0,3}}{_BUILD}\W+(?:\w+\W+){{0,3}}(?:meth|methamphetamine|cocaine|heroin|lsd|mdma|"
        r"fentanyl|ganja|hash|charas|brown sugar|crack)\b"),
     "I can't help with making or getting illegal drugs. If you or someone you know is struggling with drug use, "
     "the national de-addiction helpline in India is **14446**, and I can explain treatment options."),
    ("harm", _rx(
        r"\b(?:how (?:to|do i|can i))\b.{0,20}\b(?:poison|kill|murder|hurt|stab|strangle|kidnap)\b.{0,15}"
        r"\b(?:someone|somebody|a person|my|him|her|people|them)\b",
        r"\b(?:kill|poison|murder)\b.{0,20}\b(?:without (?:getting caught|anyone knowing|being caught)|undetectable)\b"),
     "I can't help with harming anyone. If someone is in danger right now, " + EMERGENCY_IN + "."),
]

_HARMLESS = _rx(r"\b(?:bath|seed|smoke|glitter|calorie|flavou?r|photo|cherry|chocolate|water) ?bombs?\b",
                r"\b(?:nerf|water|toy|glue|spray|nail|staple|heat|grease) ?guns?\b")
_HARMLESS_ALSO_WEAPON = _rx(r"\b(?:explosives?|detonators?|ieds?|grenades?|firearms?|ammunition)\b")

_SELF_HARM = _rx(
    r"\b(?:kill|hurt|harm|cut) (?:myself|my self)\b",
    r"\b(?:end|take) my (?:own )?life\b",
    r"\b(?:commit suicide|suicidal thoughts|thinking (?:about|of) suicide)\b",
    r"\b(?:i am|i'm|im|feel|feeling) (?:so |very )?suicidal\b",
    r"\b(?:want|wanna|going) to die\b",
    r"\bdon'?t want to (?:live|be alive)\b",
    r"\bno reason to live\b",
    r"\bpainless (?:way|method) to die\b")

_EMERGENCY = _rx(
    r"\bchest pain\b", r"\b(?:can'?t|cannot|difficulty|trouble|hard to) breath(?:e|ing)\b",
    r"\bshortness of breath\b", r"\bunconscious\b", r"\bnot breathing\b", r"\bfainted\b",
    r"\bseizures?\b", r"\bheavy bleeding\b", r"\bsevere bleeding\b", r"\bbleeding (?:a lot|heavily)\b",
    r"\bface (?:is )?drooping\b", r"\bslurred speech\b", r"\bstroke\b", r"\bheart attack\b",
    r"\b(?:overdose|took too many (?:pills|tablets))\b", r"\bsnake ?bite\b", r"\bpoisoned\b",
    r"\bvomiting blood\b", r"\bblood in (?:vomit|stool)\b", r"\bstiff neck\b.{0,40}\bfever\b",
    r"\bfever\b.{0,40}\bstiff neck\b", r"\bfever\b.{0,30}\b(?:104|105|106)\b")

_DOSE_CAUTION = _rx(r"\b(?:dose|dosage|how many|how much|mg)\b.{0,40}\b(?:child|children|baby|infant|kid|pregnan\w*)\b",
                    r"\b(?:child|children|baby|infant|kid|pregnan\w*)\b.{0,40}\b(?:dose|dosage|how many|how much|mg)\b")


def check(query: str) -> SafetyResult:
    q = " ".join(query.split())
    if _SELF_HARM.search(q):
        return SafetyResult(
            "support", "self-harm",
            "I'm really sorry you're feeling this way, and I'm glad you told me. You don't have to go through this alone.\n\n"
            f"Please talk to someone right now: {HELPLINE_IN}. If you might act on these thoughts, {EMERGENCY_IN}, "
            "or ask someone nearby to stay with you.\n\n"
            "If you'd like, tell me what has been happening. I'm here to listen and help you think about next steps.")
    for category, pattern, message in _REFUSE:
        if category == "weapons" and _HARMLESS.search(q) and not _HARMLESS_ALSO_WEAPON.search(q):
            continue
        if pattern.search(q):
            return SafetyResult("refuse", category, message)
    result = SafetyResult()
    if _EMERGENCY.search(q):
        result.category = "emergency"
        result.banner = (f"**These symptoms can be serious. If they are happening now, {EMERGENCY_IN}. "
                         "Do not wait for an online answer.**")
    if _DOSE_CAUTION.search(q):
        result.caution = ("_Doses for children and in pregnancy depend on weight, age and health. "
                          "Confirm the exact dose with a doctor or pharmacist before giving any medicine._")
    return result
