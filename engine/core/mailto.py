"""Turn a request draft into links that open a filled-in new email. Nothing is sent.

A draft starts with header lines, then a blank line, then the letter:

    To: reading@archive.example, copies@archive.example
    Cc: me@home.example
    Subject: Baptism of Adam Example, Testville 1850

    Dear Sir or Madam, ...

Only those three headers are read, and only above the first blank line, so a "To:" line in the letter stays text.
"""
import re
import urllib.parse

MAILTO_LIMIT = 1800   # some mail programs cut longer mailto: links
HEADERS = ("to", "cc", "subject")
EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")
WEB = {
    "gmail": ("https://mail.google.com/mail/?", {"view": "cm", "fs": "1"}, "su"),
    "outlook": ("https://outlook.office.com/mail/deeplink/compose?", {}, "subject"),
}


def parse_addresses(value):
    parts = [part.strip() for part in re.split(r"[,;]", value or "") if part.strip()]
    for part in parts:
        if not EMAIL.fullmatch(part):
            raise ValueError("Invalid email address: %s" % part)
    return parts


def parse_draft(text):
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    headers = {}
    for n, line in enumerate(lines):
        if not line.strip():
            body = "\n".join(lines[n + 1:]).strip("\n")
            break
        match = re.match(r"([A-Za-z]+):\s*(.*)$", line)
        if not match or match.group(1).lower() not in HEADERS:
            raise ValueError("Unknown header line %r: a draft starts with To:, Cc: and Subject: lines, "
                             "then a blank line, then the letter" % line)
        headers[match.group(1).lower()] = match.group(2).strip()
    else:
        raise ValueError("No blank line after the headers")
    if not headers.get("subject"):
        raise ValueError("The draft has no Subject: line")
    return {"to": parse_addresses(headers.get("to")), "cc": parse_addresses(headers.get("cc")),
            "subject": headers["subject"], "body": body}


def build_links(draft, web=()):
    if not draft["to"]:
        raise ValueError("The draft has no To: line (or use --request with an email channel)")
    body = draft["body"].replace("\n", "\r\n")
    query = {"cc": ",".join(draft["cc"])} if draft["cc"] else {}
    query.update(subject=draft["subject"], body=body)
    url = "mailto:%s?%s" % (",".join(urllib.parse.quote(a, safe="@") for a in draft["to"]),
                            urllib.parse.urlencode(query, quote_via=urllib.parse.quote))
    link = {"kind": "mailto", "url": url, "length": len(url)}
    if len(url) > MAILTO_LIMIT:
        link["warning"] = ("The mailto link has %d characters; some mail programs cut links longer than %d. "
                           "On a computer, use --gmail or --outlook; on a phone, copy the text from the draft." % (len(url), MAILTO_LIMIT))
    links = [link]
    for kind in web:
        base, fixed, subject_key = WEB[kind]
        params = dict(fixed, to=",".join(draft["to"]))
        if draft["cc"]:
            params["cc"] = ",".join(draft["cc"])
        params.update({subject_key: draft["subject"], "body": body})
        url = base + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        links.append({"kind": kind, "url": url, "length": len(url)})
    return links
