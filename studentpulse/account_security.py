import hashlib
import secrets
from datetime import datetime, timezone


TOKEN_PURPOSES = {"email_verification", "password_reset"}


def utc_timestamp():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def issue_account_token(db, user_id, purpose, lifetime):
    if purpose not in TOKEN_PURPOSES:
        raise ValueError("Unsupported account token purpose.")
    now = utc_timestamp()
    db.execute(
        "UPDATE account_tokens SET consumed_at=? "
        "WHERE user_id=? AND purpose=? AND consumed_at=''",
        (now, user_id, purpose),
    )
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    expires_at = (datetime.now(timezone.utc) + lifetime).replace(microsecond=0).isoformat()
    db.execute(
        "INSERT INTO account_tokens(user_id, purpose, token_hash, expires_at) "
        "VALUES (?, ?, ?, ?)",
        (user_id, purpose, token_hash, expires_at),
    )
    return token


def consume_account_token(db, token, purpose):
    if purpose not in TOKEN_PURPOSES or not isinstance(token, str) or not 20 <= len(token) <= 128:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    consumed_at = utc_timestamp()
    cursor = db.execute(
        "UPDATE account_tokens SET consumed_at=? "
        "WHERE token_hash=? AND purpose=? AND consumed_at='' AND expires_at>?",
        (consumed_at, token_hash, purpose, consumed_at),
    )
    if cursor.rowcount != 1:
        return None
    row = db.execute(
        "SELECT user_id FROM account_tokens WHERE token_hash=? AND purpose=? AND consumed_at=?",
        (token_hash, purpose, consumed_at),
    ).fetchone()
    return row["user_id"] if row else None
