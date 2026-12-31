---
name: substrait-app
version: 2026.12.30.090526
description: Build apps that deploy on the Substrait platform via upload mode (GitHub-connected apps deploy from their pushed branch with the same commands — no zip). Use whenever the user asks to build, scaffold, or package an app "for Substrait", "to upload to Substrait", or for the Substrait upload/deploy contract. The zip contains app code plus its Dockerfile(s): a backend that serves GET /health on port 8000 with its API under /api (any language or framework — the scaffold uses FastAPI) and a cicd/Dockerfile.backend, plus Flyway migrations, and an optional frontend served on port 80 (any framework — the scaffold uses React + Vite + Tailwind) with a cicd/Dockerfile.frontend. The platform generates only the Kubernetes manifests, so you never write k8s or deal with the app slug.
---

# Substrait apps

What an app must be on Substrait depends on where it runs: each installation has its own cloud,
and each organisation its own rules for how its apps are built, secured, signed in to and
designed. So the guide is not in this plugin. **Fetch it from the installation, then follow it.**

## 1. Settle which organisation the project is for, and fetch its guide

Everything that follows depends on it, so it comes before any question of design and before any
code. One script does both. In the project's root folder, at the start of any work on an app, and
again when the person moves the project to another login or organisation:

```
bash "${CLAUDE_PLUGIN_ROOT}/scripts/substrait-guide.sh"
```

- **It fetched the guide.** The folder's organisation is known and recorded, and later sessions
  and `/substrait:link` use the same one. For a new app, say which it is before you start.
- **It asks which organisation (exit 4).** The person is in several and none is recorded here.
  Show them the choices it printed and **wait for their answer**. Never pick one yourself, not even
  the active login. Then run it again with `--profile <name>`.
- **It notes that the project's own notes say another organisation.** Tell the person before going on.

The project's `CLAUDE.md` / `AGENTS.md` carries the line `Substrait organisation: <slug> on <host>`,
for a colleague's machine and for the MCP server, which cannot see what the script recorded. When
it is missing, add it as the script printed it, outside the Substrait block.

It writes the current guide to `.substrait/guide/` (never committed, never uploaded) and says
which organisation it is for. An organisation can change its rules at any time, so fetch again in
each new session instead of trusting a copy that is already there.

- **Not signed in?** It says so. Run `/substrait:login` first: the guide is the organisation's, so
  nothing can be scaffolded before the person has signed in.
- **It cannot be fetched?** Say why, in the script's own words. Do not write a new app or change an
  app's structure from memory. A small change to an app that already deploys can go on from the
  "Substrait deployment" block in the project's `CLAUDE.md` / `AGENTS.md`.

## 2. Read it, in this order

1. `.substrait/guide/SKILL.md` — the deploy contract and the workflow. Every `reference/…` path it
   names is under `.substrait/guide/`.
2. `.substrait/guide/reference/organisation-rules.md` — the organisation's own rules. Follow them
   unless the person asks for something else, and then say which rule the app departs from.
3. The other files under `reference/` when the guide sends you there. The starter files are in
   `.substrait/guide/reference/templates/`.

## Updating this skill

This skill ships inside the **`substrait` Claude Code plugin** (it's the plugin's bundled
skill, alongside the `/substrait:login`, `/substrait:link`, `/substrait:deploy`,
`/substrait:env` and `/substrait:library` commands). Update it from a terminal:

```
claude plugin update substrait@substrait
```

(Inside a Claude Code session, the `/plugin` slash command ignores arguments and just
opens the plugin manager — from there: **Installed** tab → `substrait` → **Update**.)

**In the Claude desktop app** there is no Update button — its plugin manager only enables,
disables and uninstalls. Open the built-in terminal with **Ctrl+`** and run the command there.

**If the plugin was installed from inside a project** (`claude plugin list` shows a row with
`Scope: project`), the command above will NOT update it: `claude plugin update` defaults to
`--scope user`. Run it from that project's folder as:

```
claude plugin update substrait@substrait --scope project
```

That pulls the latest version from the marketplace the plugin was installed from. The
plugin doesn't self-update, but a `SessionStart` hook checks once a day (fail-silent)
whether a newer version is published and, if so, nudges you to update —
it never changes any files itself.
