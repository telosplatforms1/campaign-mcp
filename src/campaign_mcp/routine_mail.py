"""Opt-in local IMAP review. Do not persist messages, contact details or mailbox identifiers."""

import imaplib
import os
import re
import ssl
from datetime import timedelta
from email import policy
from email.parser import BytesParser

from . import haro_digest
from . import local_research as jobs


def read(site):
    if os.getenv("DF_IMAP_SITE") != site:
        raise ValueError("Set up this website’s own inbox.")
    domains = os.getenv("DF_JOURNALIST_DOMAINS", "helpareporter.net,helpareporter.com").lower().split(",")
    if len(domains) > 10 or not all(re.fullmatch(r"[a-z0-9.-]+\.[a-z]+", d) for d in domains):
        raise ValueError("Specify trusted digest sender domains.")
    day = jobs._now() - timedelta(days=7)
    matches = {}
    with imaplib.IMAP4_SSL(
        os.environ["DF_IMAP_HOST"], ssl_context=ssl.create_default_context(), timeout=20
    ) as box:
        box.login(os.environ["DF_IMAP_USER"], os.environ["DF_IMAP_PASSWORD"])
        if box.select("INBOX", readonly=True)[0] != "OK":
            raise ValueError
        for domain in domains:
            ok, hits = box.uid(
                "SEARCH",
                None,
                "SINCE",
                day.strftime("%d-%b-%Y"),
                "SMALLER",
                str(haro_digest.LIMIT),
                "FROM",
                '"@' + domain + '"',
            )
            if ok != "OK":
                raise ValueError
            for uid in hits[0].split()[-30:]:
                ok, raw = box.uid("FETCH", uid, "(BODY.PEEK[])")
                if ok != "OK" or not isinstance(raw[0], tuple):
                    continue
                content = raw[0][1]
                msg = BytesParser(policy=policy.default).parsebytes(content, headersonly=True)
                senders = msg.get_all("from", [])
                if (
                    len(senders) != 1
                    or len(senders[0].addresses) != 1
                    or senders[0].addresses[0].domain.lower() != domain
                ):
                    continue
                for item in haro_digest.decode(content):
                    matches[item["id"]] = item
    return {"items": list(matches.values())}
