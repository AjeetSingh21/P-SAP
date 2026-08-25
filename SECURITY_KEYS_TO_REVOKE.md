# Credentials: what to revoke, and what to keep out of the repository

**Status as of 25 August 2026: this repository's history is clean.** Two Google (Gemini)
API keys were committed during earlier development. They were removed from every commit
before this repository was published, so nothing in this history contains a usable
credential — the affected files carry the placeholder `YOUR_GEMINI_API_KEY` in the working
tree *and* in every commit behind it.

That is not the same as the keys being safe. Read on.

---

## 1. Two Gemini keys still need revoking

| Key | Identify it by |
|---|---|
| `AIzaSyAQd7…wajg` | first and last characters, shown in Google AI Studio |
| `AIzaSyCNPY…MrZs` | same |

They were originally committed in `text-analyzer/Voxtral.py`,
`text-analyzer/chat_with_gemini.ipynb`, and `text-analyzer/basic_model.ipynb`.

**Scrubbing this repository does not revoke them.** The keys still exist in:

- the **predecessor private repository** the project was developed in, and its history
- any **clone, fork, or ZIP** taken of that repository before the cleanup
- anywhere else they were pasted during development

So they remain live credentials on someone's Google account until that account's owner
revokes them. Revocation is the only action that actually kills a key; removing it from one
copy of one repository does not.

**Revoke at:** Google AI Studio → API keys, or Google Cloud Console → APIs & Services →
Credentials, for the project that issued them.

**Who does it:** not the current maintainer, who did not create these keys and has no access
to the issuing account. This section exists to be forwarded to whoever owns it.

The full key values are deliberately not written down here, and should not be added. If you
need to confirm which key is which, match the leading and trailing characters in the console.

---

## 2. Two live credentials used to sit in the working tree — now moved out

| File | What it is |
|---|---|
| `resource-allocation/social-media-aut-467104-0be19bd806b4.json` | Google service-account key, containing a real private key |
| `.env` | a live `SARVAM_API_KEY` |

Neither was ever committed — `.gitignore` kept both out of every commit, so no copy of this
repository has ever contained them. **Both were moved out of the project folder on 25 August
2026** and are no longer present anywhere under it.

The reason for moving them, rather than trusting `.gitignore`: **`.gitignore` does not apply
to a ZIP.** `README.md` suggests handing this project over by compressing the folder, and a
folder ZIP would have carried both files verbatim to whoever received it. The same exposure
follows from `git add -f`, or from loosening those `.gitignore` rules. Moving them removes
the whole class of accident.

They are optional in any case: the demo runs fully offline on a local model. The Sarvam path
they enable is an opt-in tickbox that is off by default, and the project's own testing
concluded Sarvam is not needed. Anyone who wants those paths should provision their own
credentials.

**Both should still be rotated.** Moving a credential reduces the chance of leaking it; it
does not undo exposure that already happened.

This is the opposite case to the Gemini keys and the two are easy to confuse:

- **Gemini keys** — already out of your control, so **revoke**. Nothing else works.
- **These two** — still under your control, so **relocate and rotate**. Revoking is beside
  the point; not shipping them is the point.

---

## 3. What was never exposed

An earlier version of `PROJECT_STATUS.md` claimed a GCP service-account key had been
committed. That was wrong, and it made the exposure sound worse than it was. Searched across
every commit:

| Searched for | Files found |
|---|---|
| `-----BEGIN PRIVATE KEY-----` | **0** |
| `"type": "service_account"` | **0** |
| `client_email` | **0** |

No service-account key and no private key has ever been committed to this project. Two
Gemini API keys were the whole of it, and they are no longer in this history.

---

## 4. Preventing a repeat

`.gitignore` already blocks `.env`, `*.env`, `**/service-account*.json` and
`social-media-aut-*.json`. What it cannot block is a key typed directly into a `.py` or
`.ipynb`, which is exactly how the Gemini keys got in.

The pattern to reject is `AIza` followed by 35 characters. A pre-commit hook matching that
would have stopped every one of those commits:

```bash
# .git/hooks/pre-commit
if git diff --cached | grep -qE 'AIza[0-9A-Za-z_-]{35}'; then
  echo "Refusing commit: looks like a Google API key."
  exit 1
fi
```

GitHub's own secret scanning will also flag this key format on a public repository, but it
reports after the push, not before — by which point the key must be treated as compromised
regardless.
