# Security

FreeMyWallet keeps personal financial data, so security reports are welcome
and taken seriously.

## Reporting a problem

Please **do not open a public issue**. Use GitHub's private reporting: the
**Security** tab of the repository, then **Report a vulnerability**. Include
what an attacker can do, the steps to reproduce it and the version
(`/api/health` shows it). You should get an answer within a week.

## What the app protects against

The app is meant to run on your own computer and be used by you alone.

- **Other computers:** the server listens only on `127.0.0.1`.
- **Other websites open in your browser** (`freemywallet/security.py`):
  - requests addressed to any host other than `127.0.0.1` / `localhost` are
    refused (DNS rebinding);
  - changes must come from the app's own page and be sent as JSON, which
    another site cannot do without the browser asking first (CSRF);
  - a content security policy allows only the app's own scripts, the page
    cannot be framed, and API answers are not cached.
- **Text from an AI chat:** answers pasted into the app are rendered with an
  escape-first Markdown renderer; HTML and `javascript:` links in them never
  run.
- **Bad files:** a backup import is validated in full before anything is
  replaced, and the current database is copied first.

## What it does not protect against

- Malware or other people with access to your user account: the database
  (`data/freemywallet.db`) is **not encrypted**. Use your operating system's
  disk encryption and account password.
- Exposing the server on a network yourself (for example with a reverse
  proxy or port forwarding). There is no login.
- What you paste into an AI chat: the report contains your plan and
  entries; read it before sharing it.

## Supported versions

Only the latest release gets fixes.
