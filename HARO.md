# HARO inbox

Open **Campaigns → HARO inbox** in Distribution Factory. Start the app with
`campaign-mcp board` or `uv run campaign-mcp board` in a checkout. If you have
one website, the inbox uses its saved public topics and competitors. With
multiple sites, choose a website under **Topics**. You can also enter your own
terms for this tab. Use **Campaigns** to return. Copy drafts before leaving.

For a standalone reader, run `campaign-mcp haro example.com`. In a source checkout,
use `uv run campaign-mcp haro example.com`. Keep the terminal running. A private
browser tab opens on the loopback interface. Use Ctrl+C to stop the server.
The app is optional. It requires no AI subscription, hosted service or ad account.

## Connect the free feed

The default source checkout installs the MIT-licensed Connectively extension
alongside the app. Run `uv sync` from the project root or install both
packages into one environment with `python -m pip install . ./extensions/connectively`.
For email alone install just the core with `python -m pip install .`.
No shared API keys, paid seat, AI provider or mailbox permission is needed.

1. Open **HARO inbox**. Choose **Sign in with Connectively**.
2. In the authorization window use your own free Connectively account. Return
   to this inbox after approval. Use **Continue sign-in** if a popup was blocked.
3. The reader calls [questions_listOpen](https://www.connectively.us/mcp)
   over MCP, selects HARO records and shows deadlines and AI restrictions.
   It checks topics from your local profile on your device. No website details,
   notes or drafts go to Connectively during refresh. The app sends the OAuth
   and MCP requests necessary to identify the app and retrieve the feed.
4. Choose **Topic matches** to narrow the list. Use **Refresh questions** or
   enable 15-minute refresh while this tab remains open. A successful full
   refresh updates matching provider IDs in place and retains drafts. Removed
   questions become read-only. Email imports remain separate. If the same
   opportunity arrives through both channels, respond only once.
5. Choose **Draft matches** to prepare up to five relevant, unanswered questions,
   ordered by topic fit and deadline. Or open one question, add experience or
   evidence and select **Draft with Humanizer**. Confirm sharing the listed
   questions, outlets, limits, site, matching topics and notes with your selected
   signed-in Codex or Claude Code client. This uses your subscription. DF applies
   its full Humanizer skill and asks for missing facts when needed. No email
   digests go to the model. Requests without a verified deadline, question ID
   or permission for AI stay manual.
6. Open **Drafts** to check the answer against the original and edit it. Drafts
   last until you reload, clear or close this tab. Use **Copy answer** or
   **Open on Connectively** for manual handling. Follow the reporter’s rules.
7. For [Connectively Business](https://www.connectively.us/mcp), choose **Load
   expert profiles**, select the author and choose **Review & submit**.
   Confirm the exact text and profile for that question. DF checks the feed
   again and sends only that answer. Submitted answers move to **Done**.
   If delivery is uncertain, check your submitted answers on Connectively.
   DF blocks repeat attempts for that question during this server session.
   Confirm prior submissions yourself after a restart or when using another channel.

The optional extension uses browser OAuth with PKCE and a random loopback
callback port. A sign-in attempt expires after ten minutes. Tokens stay in the
local server process. **Disconnect** forgets the local tokens and stops feed
refresh. **Clear session** also discards the current list and drafts. Restarting
the server requires signing in again. Close the server when finished.

## Email fallback

Use your [own HARO subscription](https://www.helpareporter.com/) if you prefer
email or a connection fails. No automatic fallback reads anyone's mail.
Launching the inbox doesn't change discovery settings or enroll you. The
example mode is separate from real requests.

* **Apple Mail on macOS** — choose **Check Apple Mail** if your subscribed
  address is already in Mail. Approve macOS Automation access to Mail for the
  launcher if prompted. The OS permission is broader than the query. The app
  only requests matching messages from the combined Inbox. If Mail is empty
  or mail is automatically archived, import the original digest manually.
* **Any mail client** — choose **Import digest**. Paste the full text, including
  Summary, Deadline and Query labels, or select exported .eml or UTF-8 .txt
  files under 3 MB each. In Gmail on desktop, open a message, select More,
  then Download message. In Outlook, use Save as to obtain an .eml if available.
* **Optional IMAP** — for a mailbox that supports password-based IMAP over
  TLS, run `campaign-mcp haro example.com --imap-host imap.example.com --imap-user me@example.com`.
  Use only your own trusted mail server. Enter an app password at the terminal
  prompt, never in chat. It stays in the server process until you stop it.
  The app uses port 993, a read-only inbox and BODY.PEEK. Accounts that require
  OAuth can use an already signed-in Apple Mail account or file import instead.

The email reader can check the past seven days, up to 30 messages per check from
helpareporter.com or helpareporter.net. The From header is a filter, not proof
of authenticity. Confirm the original message. You can opt into a 15-minute
check while the tab is open. Browser sleep may delay it. Use **Stop auto-check**
to stop. No account is accessed when you open the app or try an example.

## Write an answer

Questions are grouped by status. Search text, sort by deadline or best match,
or show only matches. Initial terms come from the site's public profile. Use
**Topics** for a session-only change, or repeat `--topic` to override the list.

Review the full question and restrictions in the email. Parsing is best effort.
Some requests may be missed. The reader interprets named US time zones and
UTC/GMT with English month names or ISO dates. A year omitted from a deadline
is inferred from the message date or the current date for pasted text. Check
ambiguous times, dates and addresses manually. Expired requests are read-only.
Word limits and no-AI notices are hints. Follow the original instructions even
when a hint is missing.

Write from personal experience. For email requests, copy the answer and the verified masked address
into your own mail client, review, and submit there. **Mark done** only changes
the local list. Follow the [HARO source rules](https://www.helpareporter.com/terms).
Email replies stay manual. There is no bulk submission.

Questions and drafts stay in memory. Copy any answer you want to keep before
reloading the page, clearing the session, or closing the tab. Reopen the terminal's
private link after a refresh. The clipboard and any saved email files are under
your control. No private requests, addresses or answers are written to the
research database, analytics or logs. Connectively receives profile lookups and individually approved submissions. Keep the
private link in your own browser.


## Test without a live account

Run `uv sync --extra browser --extra google` and `uv run pytest`. With Node
installed, run `node tests/haro_topics.cjs` to check phrase boundaries. With
Google Chrome available, run `uv run --extra browser python examples/check_haro.py`
for desktop and mobile browser tests. They use fictional questions and a
mock authorization and MCP transport. No provider credentials are required.

Run `python examples/check_haro.py --board --answers` in the project environment
to test matched drafting, editing, cancellation and delivery with mock accounts.
