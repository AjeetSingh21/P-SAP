# Credentials in this repository's git history

**Written 31 July 2026.** Hand this to whoever owns the Google account that issued these
keys. They are not revocable by the current maintainer, who did not create them.

---

## What to revoke

**Two Google (Gemini) API keys**, identifiable by their opening characters:

| Key | Where it was committed |
|---|---|
| `AIzaSyAQd7…wajg` | `text-analyzer/Voxtral.py`, `text-analyzer/chat_with_gemini.ipynb` |
| `AIzaSyCNPY…MrZs` | `text-analyzer/basic_model.ipynb` |

Revoke at **Google AI Studio → API keys**, or **Google Cloud Console → APIs & Services →
Credentials** for the project that issued them.

Full values are in the repository history and are deliberately not reproduced here.
To read one:

```
git log --all --oneline -- text-analyzer/Voxtral.py
git show <commit>:text-analyzer/Voxtral.py
```

---

## What is NOT exposed

`PROJECT_STATUS.md` stated that a **GCP service-account key** was also committed.
**That is incorrect**, and it made the exposure sound worse than it is. Searched across
every commit in the repository:

| Searched for | Files found |
|---|---|
| `-----BEGIN PRIVATE KEY-----` | **0** |
| `"type": "service_account"` | **0** |
| `client_email` | **0** |

No service-account key, no private key, no OpenAI or Anthropic key. Two Gemini API keys
is the whole of it.

---

## One credential that IS live, and needs the opposite treatment

Everything above is about the git history. This is not, and the distinction is the whole
point of the section.

A **Google service-account key with a real private key** sits in the working tree, in
`resource-allocation/`, matching the `social-media-aut-*.json` rule in `.gitignore`. It has
**never been committed** — verified two ways:

| Check | Result |
|---|---|
| The file, under any name, in any commit | **not present** |
| Any commit containing a private-key payload line (`^MI…`) | **none** |
| `service_account` / `BEGIN PRIVATE KEY` strings in history | only inside **this file's own table above** |

So publishing the repository does not expose it, and there is nothing to scrub. That makes
it the *opposite* case to the Gemini keys, and it needs the opposite response:

- **The Gemini keys**: in history forever, so **revoke** — the file is beyond recall.
- **This key**: not in history at all, so **rotate it and move it out of the working
  tree**. What is protecting it today is a single `.gitignore` line. One `git add -f`, one
  rule edit, one copy of the folder shared as a ZIP, and it is out — and a ZIP of the
  project folder is exactly what the README tells people to send.

It is not urgent in the way an already-leaked key is. It is also the only credential here
that a careless action could still leak, which is a different kind of risk and should not
be filed under "not exposed" just because the history is clean.

---

## Current exposure, stated plainly

- **The working tree is clean.** All three files now carry the placeholder
  `"YOUR_GEMINI_API_KEY"`. Nothing leaks to someone who clones today and reads the files.
- **The history is not.** The keys remain in 69 historical commits and can be recovered by
  anyone who can clone the repository.
- **The repository is private**, so that is currently limited to people with access.

**The risk is therefore bounded but real, and it becomes unbounded the moment the
repository is made public.** These keys must be revoked *before* any decision to publish,
not after.

---

## Why removing them from history is not the fix

Rewriting history (`git filter-repo`, BFG) would remove the keys from this copy, but:

- every existing clone and fork keeps them
- GitHub retains unreferenced objects, which stay reachable by commit SHA
- anyone who already pulled has them regardless

**Revocation is the only thing that actually works.** A revoked key in a public commit is
a dead string; an unrevoked key in a private repo is a live credential.

History rewriting is optional tidiness *after* revocation, and it is not worth the
disruption on a repo with active branches.

---

## Preventing a repeat

`.gitignore` already blocks `.env`, `*.env`, `**/service-account*.json` and
`social-media-aut-*.json`. What it cannot block is a key typed directly into a `.py` or
`.ipynb`, which is exactly how these three got in.

The pattern to look for is `AIza` followed by 35 characters. A pre-commit hook rejecting
that would have stopped all 69 commits.
