"""Local-only preprocessing. Redaction is not guaranteed anonymization."""
import re

_PATTERNS = [
    (r'https?://\S+|t\.me/\S+', '[LINK]'),
    (r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[EMAIL]'),
    (r'(?<!\w)@[\w.]+', '[HANDLE]'),
    (r'(?<!\w)(?:\+?\d[\s().-]*){7,}(?!\w)', '[NUMBER]'),
    (r'\b(?:sk-|ghp_|github_pat_)[\w-]+', '[SECRET]'),
    (r'\b(?:\d{1,3}\.){3}\d{1,3}\b', '[IP]'),
]

def mask(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text

def training_candidate(message: str, corrected: str, *, training_consent: bool,
                       operator_consent: bool, local_generalizer):
    """Return an unapproved candidate, never persist raw messages or call a remote model.
    Caller must verify both consents and supply a trusted local generalizer.
    """
    if training_consent is not True or operator_consent is not True:
        return None
    if not all(isinstance(v,str) and 0 < len(v.strip()) <= 4000 for v in (message,corrected)):
        raise ValueError("Invalid example")
    result = local_generalizer(mask(message), mask(corrected))
    if not isinstance(result,dict) or set(result) != {"input","output"}:
        raise ValueError("Invalid generalized example")
    if not all(isinstance(v,str) and 0 < len(v.strip()) <= 1000 for v in result.values()):
        raise ValueError("Invalid generalized text")
    return {"input":mask(result["input"]), "output":mask(result["output"]),
            "status":"pending_privacy_review"}
