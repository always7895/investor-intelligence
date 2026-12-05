from __future__ import annotations; import os, re; __all__ = ["CONTACT_RE", "CONTROL_CHARS_RE", "SecContactError", "sec_identity_headers"]; CONTACT_RE, CONTROL_CHARS_RE, _PRINTABLE_ASCII_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"), re.compile(r"[\x00-\x1f\x7f-\x9f]"), re.compile(r"^[\x20-\x7e]+$"); DEFAULT_PRODUCT = "Investor Intelligence/2.1"; _MISSING_CONTACT_MESSAGE, _OVERRIDE_MESSAGE = "SEC_CONTACT_EMAIL must be configured locally as a valid contact address", "SEC_USER_AGENT must include SEC_CONTACT_EMAIL"; _CONTROL_MESSAGE, _PRODUCT_MESSAGE, _UNADMITTED_MESSAGE = "SEC contact or User-Agent must not contain control characters", "product label must be a non-empty visible label", "SEC_IDENTITY_HEADERS_UNADMITTED"
class SecContactError(RuntimeError): pass
_contains_control = lambda value: CONTROL_CHARS_RE.search(value) is not None; _transport_admitted = lambda value: 1 <= len(value) <= 512 and _PRINTABLE_ASCII_RE.fullmatch(value) is not None
def sec_identity_headers(product: str = DEFAULT_PRODUCT) -> dict[str, str]:
    raw_contact = os.getenv("SEC_CONTACT_EMAIL", "")
    if _contains_control(raw_contact): raise SecContactError(_CONTROL_MESSAGE)
    if not CONTACT_RE.fullmatch(contact := raw_contact.strip()): raise SecContactError(_MISSING_CONTACT_MESSAGE)
    if _contains_control(product) or not (label := product.strip()): raise SecContactError(_PRODUCT_MESSAGE)
    raw_override = os.getenv("SEC_USER_AGENT", None)
    if raw_override is not None and _contains_control(raw_override): raise SecContactError(_CONTROL_MESSAGE)
    value = f"{label} {contact}" if raw_override is None else raw_override.strip()
    if _contains_control(value): raise SecContactError(_CONTROL_MESSAGE)
    if contact not in value: raise SecContactError(_OVERRIDE_MESSAGE)
    if not _transport_admitted(contact) or not _transport_admitted(value): raise SecContactError(_UNADMITTED_MESSAGE)
    return {"User-Agent": value, "From": contact}
