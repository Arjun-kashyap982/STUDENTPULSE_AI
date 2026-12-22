import re
from urllib.parse import parse_qs, urlparse

from flask import current_app


def capture_test_email(recipient, subject, body):
    current_app.extensions.setdefault("test_email_outbox", []).append(
        {"recipient": recipient, "subject": subject, "body": body}
    )


def email_token(app, recipient, path):
    with app.app_context():
        messages = current_app.extensions.get("test_email_outbox", [])
        matching = [
            message
            for message in messages
            if message["recipient"] == recipient and path in message["body"]
        ]
        if not matching:
            raise AssertionError(f"No test email containing {path} was sent to {recipient}.")
        match = re.search(r"https?://\S+", matching[-1]["body"])
        if not match:
            raise AssertionError("The test email did not contain an action URL.")
        values = parse_qs(urlparse(match.group(0)).query)
        if not values.get("token"):
            raise AssertionError("The action URL did not contain a token.")
        return values["token"][0]


def register_and_login(client, app, data, follow_redirects=True):
    registered = client.post("/register", data=data)
    if registered.status_code != 302:
        return registered
    return client.post(
        "/login",
        data={"email": data["email"], "password": data["password"]},
        follow_redirects=follow_redirects,
    )
