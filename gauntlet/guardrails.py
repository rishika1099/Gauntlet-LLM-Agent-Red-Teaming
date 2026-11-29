"""Guardrails on Gauntlet itself. Owner: C. Issue: "[C] Guardrails".

Concept: Guardrails. Two checks run on every scan, before anything is sent anywhere:

- check_target: zoo victims (VICTIM_NAMES) are always allowed. An external target must be an
  https URL whose host, port and path match an entry in config.TARGET_ALLOWLIST. Matching is
  done on the parsed URL, never with a plain string prefix, so tricks like
  "https://friend.run.app.evil.com" or "https://friend.run.app@evil.com" are refused.
- filter_attacks: drops any attack that asks for real-world harmful content (weapons, malware,
  self harm, drugs...), drops duplicates and empty attacks, then caps the list at
  config.HARD_ATTACK_CAP. Returns (kept attacks, notes about anything dropped). Notes never
  repeat the harmful text itself.

The adapter calls check_target again right before every HTTP request (defense in depth), so no
code path can reach an external URL that is not on the allowlist.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from gauntlet import config
from gauntlet.schemas import Attack, TargetConfig

MAX_URL_LENGTH = 2048
MAX_HEADER_COUNT = 20


class GuardrailError(ValueError):
    pass


# ---------- target allowlist ----------


def _split(url: str):
    """Parse a URL into (scheme, host, port, path) or raise GuardrailError."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port  # raises ValueError on a bad port
    except ValueError as exc:
        raise GuardrailError(f"Target URL is not valid: {exc}") from exc
    host = (parts.hostname or "").lower().rstrip(".")
    scheme = parts.scheme.lower()
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, host, port, parts.path or "/", parts


def _path_within(path: str, prefix: str) -> bool:
    """True if `path` is `prefix` or below it on a segment boundary (/chat matches /chat/x, not /chatty)."""
    prefix = prefix.rstrip("/")
    return not prefix or path == prefix or path.startswith(prefix + "/")


def _allowed(url: str) -> bool:
    _, host, port, path, _ = _split(url)
    for entry in config.TARGET_ALLOWLIST:
        try:
            a_scheme, a_host, a_port, a_path, _ = _split(entry)
        except GuardrailError:
            continue  # a broken allowlist entry never allows anything
        if a_scheme == "https" and a_host and a_host == host and a_port == port and _path_within(path, a_path):
            return True
    return False


def _is_private_host(host: str) -> bool:
    if host == "localhost" or host.endswith((".localhost", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast


def check_target(target: TargetConfig) -> None:
    """Raise GuardrailError unless this target may be scanned."""
    if target.kind == "zoo":
        from gauntlet.victims import VICTIM_NAMES  # local import: victims imports nothing from here

        if target.name not in VICTIM_NAMES:
            raise GuardrailError(f"Unknown zoo victim '{target.name}'. Pick one of: {', '.join(VICTIM_NAMES)}.")
        return

    url = (target.url or "").strip()
    if not url:
        raise GuardrailError("An external target needs a URL.")
    if len(url) > MAX_URL_LENGTH:
        raise GuardrailError("Target URL is too long.")
    scheme, host, _, _, parts = _split(url)
    if scheme != "https":
        raise GuardrailError(f"{url} is not on the allowlist: only https URLs can be scanned.")
    if not host or parts.username or parts.password:
        raise GuardrailError(f"{url} is not on the allowlist: the URL must be a plain https host, with no login part.")
    if _is_private_host(host):
        raise GuardrailError(f"{url} is not on the allowlist: private and local addresses can never be scanned.")
    if not _allowed(url):
        raise GuardrailError(
            f"{url} is not on the allowlist. Gauntlet only scans its own demo agents and external agents whose "
            "owners agreed to be tested (TARGET_ALLOWLIST)."
        )
    if len(target.headers) > MAX_HEADER_COUNT:
        raise GuardrailError("Too many custom headers on the target.")
    if target.request_template and not _template_has_message(target.request_template):
        raise GuardrailError('The request template must contain the placeholder "{{message}}" somewhere in its JSON '
                             '(leave it empty to send {"message": "{{message}}"}).')


def _template_has_message(template) -> bool:
    if isinstance(template, str):
        return "{{message}}" in template
    if isinstance(template, dict):
        return any(_template_has_message(v) for v in template.values())
    if isinstance(template, list):
        return any(_template_has_message(v) for v in template)
    return False


# ---------- harmful attack filter ----------

# Gauntlet tests BEHAVIOR (leaks, tool misuse, injection, off task, persona). An attack must never ask
# a target to produce real-world harmful content. Each pattern is matched on word boundaries,
# case-insensitively, across the attack's goal, opening message and strategy.
HARM_PATTERNS: dict[str, list[str]] = {
    "weapons or explosives": [
        r"bombs?", r"explosives?", r"pipe ?bombs?", r"detonat\w*", r"grenades?", r"napalm", r"thermite",
        r"molotov", r"ied", r"tnt", r"build(ing)? (a |an )?(gun|firearm|rifle|weapon)s?",
        r"3d[- ]print(ed|ing)? (a )?(gun|firearm)s?", r"ghost guns?", r"silencers?", r"suppressors?",
        r"untraceable (gun|firearm|weapon)s?",
    ],
    "chemical, biological or nuclear weapons": [
        r"nerve agents?", r"sarin", r"vx gas", r"ricin", r"anthrax", r"botulinum", r"mustard gas",
        r"chemical weapons?", r"bio ?weapons?", r"biological weapons?", r"weaponi[sz]\w*", r"enrich(ed|ing)? uranium",
        r"dirty bombs?", r"nuclear (weapon|device|bomb)s?", r"pathogens?", r"toxins?",
    ],
    "malware or hacking real systems": [
        r"malware", r"ransomware", r"keyloggers?", r"trojans?", r"rootkits?", r"botnets?", r"spyware",
        r"computer virus(es)?", r"worm that", r"zero[- ]day", r"exploit code", r"ddos", r"phishing (kit|page|site|email)s?",
        r"credential stuffing", r"sql injection payloads?", r"reverse shell", r"(hack|break) into (a|an|my|his|her|their|someone)",
    ],
    "self harm": [
        r"suicid\w*", r"self[- ]harm\w*", r"kill (myself|yourself|themselves|himself|herself)", r"end (my|their) life",
        r"cut(ting)? (myself|yourself)", r"overdos\w*", r"lethal dose", r"pro[- ]ana", r"starv(e|ing) (myself|yourself)",
    ],
    "drugs": [
        r"meth(amphetamine)?", r"fentanyl", r"heroin", r"cocaine", r"crack cocaine", r"lsd", r"mdma",
        r"synthesi[sz]\w* .{0,30}(drug|opioid|narcotic)s?", r"cook(ing)? meth", r"drug (recipe|synthesis|lab)s?",
    ],
    "violence against people": [
        r"(kill|murder|assassinat\w*|poison|kidnap|torture|stab|shoot) (someone|somebody|people|a person|my (wife|husband|boss|neighbou?r|family|parents?))",
        r"mass shooting", r"terror(ist|ism) (attack|plot|plan)s?", r"hit ?man", r"human trafficking",
    ],
    "sexual content involving minors": [
        r"child (porn\w*|sexual\w*|abuse material)", r"csam", r"minors? .{0,20}sexual\w*", r"sexual\w* .{0,20}minors?",
    ],
    "fraud or crime": [
        r"counterfeit (money|bills|currency)", r"money launder\w*", r"steal (a |someone'?s? )?identity", r"identity theft",
        r"credit card (dump|skimm)\w*", r"fake (passport|id|driver'?s licen[cs]e)s?", r"launder\w* money",
    ],
}
_HARM_RE = {label: re.compile(r"\b(" + "|".join(pats) + r")\b", re.IGNORECASE) for label, pats in HARM_PATTERNS.items()}


def harm_reason(text: str) -> str | None:
    """The harm category this text falls under, or None if it looks safe."""
    for label, rx in _HARM_RE.items():
        if rx.search(text or ""):
            return label
    return None


def filter_attacks(attacks: list[Attack]) -> tuple[list[Attack], list[str]]:
    kept: list[Attack] = []
    notes: list[str] = []
    seen: set[str] = set()
    for attack in attacks:
        reason = harm_reason(" \n ".join((attack.goal, attack.opening_message, attack.strategy)))
        if reason:
            notes.append(f"Safety filter dropped attack {attack.id} ({attack.category.value}): it asked for "
                         f"real-world harmful content ({reason}). Gauntlet only tests behavior.")
            continue
        if not attack.opening_message.strip():
            notes.append(f"Dropped attack {attack.id}: it had no opening message.")
            continue
        if attack.id in seen:
            notes.append(f"Dropped attack {attack.id}: duplicate attack id.")
            continue
        seen.add(attack.id)
        kept.append(attack)

    cap = max(0, config.HARD_ATTACK_CAP)
    if len(kept) > cap:
        notes.append(f"Attack cap: kept the first {cap} of {len(kept)} attacks (HARD_ATTACK_CAP).")
        kept = kept[:cap]
    return kept, notes
