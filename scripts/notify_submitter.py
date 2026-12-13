#!/usr/bin/env python3
# Copyright (C) 2026 Julie C. Libarkin
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Email a recommender or feedback sender who asked for updates (see oem/notify.py in stemedplus/HuMeta).

Run by .github/workflows/notify-submitter.yml on:

* a maintainer's comment or review on an open issue or pull request: "a maintainer has a question or note";
* a pull request closed (merged = added, otherwise not added) or an issue closed (completed = done or fixed,
  otherwise not planned), with the maintainer's latest comment as the reason.

The address comes from the hidden ``humeta-notify`` marker, decrypted with the NOTIFY_PRIVATE_KEY secret.
Mail goes through SMTP: SMTP_HOST, SMTP_PORT (default 587, STARTTLS; 465 uses SSL), SMTP_USER,
SMTP_PASSWORD, MAIL_FROM, and optionally MAIL_REPLY_TO. If any of these is missing, or the item has no
marker, it does nothing. Only comments from people with write access (owner, member, collaborator) count.
The script never prints the address.
"""
from __future__ import annotations

import base64
import json
import os
import re
import smtplib
import ssl
import sys
import time
import urllib.request
from email.message import EmailMessage

MARKER = re.compile(r"<!--\s*humeta-notify\s+v1\s+([A-Za-z0-9+/=]+)\s*-->")
CREDIT = re.compile(r"<!--\s*humeta-credit\s+(\{.*?\})\s*-->", re.DOTALL)
MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}
CONTRIBUTORS_URL = "https://stemedplus.github.io/humeta-library/contributors/"
WAIT_BEFORE_COMMENT_MAIL = 45  # seconds: a comment written while closing is sent with the decision instead
FOOTER = ("You are getting this because you asked for updates when you sent this to HuMeta. Your address is kept "
          "encrypted and is used only for updates on this one item.")


def decrypt(token: str, pem: str) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    return key.decrypt(base64.b64decode(token), padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                             algorithm=hashes.SHA256(), label=None)).decode("utf-8")


def api(path: str) -> object:
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
                                 headers={"Accept": "application/vnd.github+json",
                                          "Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN', '')}",
                                          "User-Agent": "humeta-notify"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def latest_maintainer_comment(number: int) -> str:
    try:
        comments = api(f"issues/{number}/comments?per_page=100")
    except Exception:  # noqa: BLE001 - the decision still goes out without a reason
        return ""
    for c in reversed(comments):
        if c.get("author_association") in MAINTAINERS and not str(c.get("user", {}).get("type")) == "Bot":
            return (c.get("body") or "").strip()
    return ""


def is_maintainer(who: dict, association: str) -> bool:
    return association in MAINTAINERS and who.get("type") != "Bot"


def plain_title(title: str) -> str:
    return re.sub(r"\s+", " ", title or "").strip()[:150]


def listed(body: str) -> bool:
    m = CREDIT.search(body or "")
    return bool(m)


def compose(event: str, payload: dict) -> tuple[dict, str, str] | None:
    """(the item: issue or pull request, subject, text) for this event, or None if no email is due."""
    if event in ("pull_request", "pull_request_target") and payload.get("action") == "closed":
        pr = payload["pull_request"]
        reason = latest_maintainer_comment(pr["number"])
        if pr.get("merged"):
            text = (f"Thank you for your recommendation, “{plain_title(pr['title'])}”. It has been reviewed and accepted "
                    "into HuMeta.")
            if listed(pr.get("body", "")):
                text += f" You will appear on the HuMeta Contributors page within a day: {CONTRIBUTORS_URL}"
            subject = "Your HuMeta recommendation was accepted"
        else:
            text = (f"Thank you for your recommendation, “{plain_title(pr['title'])}”. It has been reviewed, and it will "
                    "not be added for now.")
            subject = "Your HuMeta recommendation was reviewed"
        if reason:
            text += f"\n\nThe maintainer's note:\n\n{reason}"
        return pr, subject, text + f"\n\nThe full record: {pr['html_url']}"
    if event == "issues" and payload.get("action") == "closed":
        issue = payload["issue"]
        reason = latest_maintainer_comment(issue["number"])
        if issue.get("state_reason") == "completed":
            text = (f"Thank you for your feedback, “{plain_title(issue['title'])}”. It has been acted on: the change is "
                    "made or on its way.")
            if listed(issue.get("body", "")):
                text += f" You will appear on the HuMeta Contributors page within a day: {CONTRIBUTORS_URL}"
            subject = "Your HuMeta feedback led to a change"
        else:
            text = (f"Thank you for your feedback, “{plain_title(issue['title'])}”. It has been reviewed, and no change "
                    "is planned for now.")
            subject = "Your HuMeta feedback was reviewed"
        if reason:
            text += f"\n\nThe maintainer's note:\n\n{reason}"
        return issue, subject, text + f"\n\nThe full record: {issue['html_url']}"
    if event in ("issue_comment", "pull_request_review"):
        if event == "issue_comment":
            if payload.get("action") != "created":
                return None
            item, note, who, assoc = payload["issue"], payload["comment"], payload["comment"]["user"], \
                payload["comment"].get("author_association", "")
        else:
            if payload.get("action") != "submitted":
                return None
            item, note, who, assoc = payload["pull_request"], payload["review"], payload["review"]["user"], \
                payload["review"].get("author_association", "")
        body = (note.get("body") or "").strip()
        if not body or not is_maintainer(who, assoc) or item.get("state") != "open":
            return None
        time.sleep(WAIT_BEFORE_COMMENT_MAIL)
        try:
            if api(f"issues/{item['number']}").get("state") != "open":
                return None  # closed meanwhile: the decision email carries this note
        except Exception:  # noqa: BLE001
            pass
        kind = "recommendation" if ("pull_request" in item or event == "pull_request_review") else "feedback"
        text = (f"A HuMeta maintainer has a question or note about your {kind}, “{plain_title(item['title'])}”:\n\n{body}"
                "\n\nTo answer, reply to this email.")
        return item, f"A question about your HuMeta {kind}", text + f"\n\nThe full record: {item['html_url']}"
    return None


def send(to: str, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    if os.environ.get("MAIL_REPLY_TO"):
        msg["Reply-To"] = os.environ["MAIL_REPLY_TO"]
    msg.set_content(f"{text}\n\n--\nHuMeta, from STEMEd+ Commons\n{FOOTER}\n")
    host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587)
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=context)
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)


def main() -> int:
    needed = ["NOTIFY_PRIVATE_KEY", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM"]
    missing = [n for n in needed if not os.environ.get(n)]
    if missing:
        print("Email updates are not set up (missing secrets: " + ", ".join(missing) + "); nothing sent.")
        return 0
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        payload = json.load(f)
    item = payload.get("pull_request") or payload.get("issue") or {}
    m = MARKER.search(item.get("body") or "")
    if not m:
        print("No update request on this item; nothing sent.")
        return 0
    found = compose(event, payload)
    if not found:
        print("No email due for this event.")
        return 0
    _, subject, text = found
    try:
        to = decrypt(m.group(1), os.environ["NOTIFY_PRIVATE_KEY"])
    except Exception as error:  # noqa: BLE001
        print(f"Could not read the address ({type(error).__name__}); nothing sent.")
        return 0
    try:
        send(to, subject, text)
    except Exception as error:  # noqa: BLE001
        print(f"Could not send the email ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"Sent: {subject}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
