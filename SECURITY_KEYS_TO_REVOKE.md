# Credentials: what to revoke, and what to keep out of the repository

**Status as of 26 August 2026: this repository's history is clean.** Four credentials were
committed during earlier development — two Google (Gemini) API keys, a Hugging Face access
token, and a Sarvam AI key. All four were removed from every commit before this repository
was published, so nothing in this history contains a usable credential: the affected files
carry `YOUR_GEMINI_API_KEY`, `YOUR_HUGGINGFACE_TOKEN` and `YOUR_SARVAM_API_KEY` placeholders
in the working tree *and* in every commit behind it.

That is not the same as the keys being safe. Read on.

---

## 1. Four credentials were committed. Two are closed; two are outstanding.

| Credential | Identify it by | Originally committed in | Status |
|---|---|---|---|
| Google (Gemini) API key | `AIzaSyAQd7…wajg` | `text-analyzer/Voxtral.py`, `text-analyzer/chat_with_gemini.ipynb` | ⚠ **OUTSTANDING** |
| Google (Gemini) API key | `AIzaSyCNPY…MrZs` | `text-analyzer/basic_model.ipynb` | ⚠ **OUTSTANDING** |
| Hugging Face user access token | `hf_uKIz…TmjR` | `text-analyzer/AUtomate.ipynb` | ✅ closed — no token exists on the account (26 Aug) |
| Sarvam AI API key | `sk_lj7a…r11X` | `voice-assistant/Untitled0.ipynb` | ✅ **revoked 26 Aug 2026** |

**The Sarvam key was revoked** at <https://dashboard.sarvam.ai> — the same address
`call-agent/frontend/sarvam_llm.py:74` points people at to obtain one.

**The Hugging Face token no longer exists** on the account
(<https://huggingface.co/settings/tokens> lists none). Either it was deleted at some point, or
Hugging Face's own leak detection removed it — that page states they scan for leaked tokens and
remove them. Nothing to do.

**The two Gemini keys are the outstanding item, and they are not revocable by this project's
maintainers** — they were issued from a Google account nobody here controls. Everything below
concerns them. If you have inherited this project and that revocation never happened, it is
still worth chasing: the keys are live until someone clicks revoke.

*Separately, a **second, different** Sarvam key sits in the `.env` moved out of the project
(§2). It was never committed, so it is not part of this list, but it is live and worth
rotating.*

*The last two were found late, by GitHub's own push protection rejecting the first attempt
to publish — not by the audit that preceded it, which searched for Google key formats and
did not think to look for the others. Worth recording: the search was for the credential
that was known about, and it found exactly that. The Hugging Face token sat inside a
commented-out `login(...)` line, which is why reading the file casually would not surface it
either. If you audit this repository again, scan for credential **shapes** across every
format, not for the ones you already know are there.*

**Scrubbing this repository does not revoke them.** The keys still exist in:

- the **predecessor private repository** the project was developed in, and its history
- any **clone, fork, or ZIP** taken of that repository before the cleanup
- anywhere else they were pasted during development

So all four remain live credentials on their respective accounts until an owner revokes
them. Revocation is the only action that actually kills a key; removing it from one copy of
one repository does not.

**Revoke the Gemini keys at:** Google AI Studio → API keys, or Google Cloud Console → APIs &
Services → Credentials, for the project that issued them.

**Who does it:** the Gemini keys were not created by the current maintainer, who has no
access to the issuing account — that part of this document exists to be forwarded to whoever
owns it. The Hugging Face and Sarvam credentials belong to accounts used during development
and should be revoked by whoever holds them.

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

No service-account key and no private key has ever been committed to this project. The
committed credentials were the four API keys and tokens listed in section 1, and none of
them is in this history any more.

*This section previously ended "Two Gemini API keys is the whole of it." That was true of
what had been searched for, not of what was there — the Hugging Face token and the Sarvam
key were both present and both missed. The claim about service-account keys still stands and
was verified across every commit; the claim about completeness did not.*

---

## 4. Preventing a repeat

`.gitignore` already blocks `.env`, `*.env`, `**/service-account*.json` and
`social-media-aut-*.json`. What it cannot block is a key typed directly into a `.py` or
`.ipynb`, which is exactly how the Gemini keys got in.

A pre-commit hook rejecting the common credential shapes would have stopped every one of
those commits. Note it must cover more than the format you happen to know about — the
Hugging Face token in this repository went unnoticed by an audit that searched only for
Google keys:

```bash
# .git/hooks/pre-commit
if git diff --cached | grep -qE 'AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{20,}|sk_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{36}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY'; then
  echo "Refusing commit: this looks like a credential."
  exit 1
fi
```

Notebooks deserve particular suspicion. Three of the four credentials here were in `.ipynb`
files, one of them inside a commented-out line, and notebooks also store execution output —
so a key can survive in a saved traceback even after the code that used it is changed.

GitHub's **push protection** is the reason this repository is clean rather than merely
believed to be: it rejected the first publication attempt outright and named the file, line
and commit of the Hugging Face token. That is a block before the objects are accepted, not an
alert afterwards. Do not rely on it as the primary control — it fires late, after a full
upload, and it only knows the formats it knows — but do not disable it either. Here it caught
what a deliberate audit had missed.
