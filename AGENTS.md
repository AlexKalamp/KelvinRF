# KelvinRF — Agent & Git Workflow

- **Public GitHub repository:** `https://github.com/AlexKalamp/KelvinRF` (remote `origin`, default branch `main`; formerly `project-satellite`).
- **Always upload code changes:** Every time you finish making changes to the code, run the relevant tests/checks, commit your changes, and push them to GitHub (`git push -u origin main`, or the current branch).
- **Auto-push hook:** A local `.git/hooks/post-commit` hook is installed to automatically push commits to `origin` (bypass for a single commit with `SKIP_AUTO_PUSH=1` only when explicitly requested).
- **Keep the public repo clean:** Never commit files ignored by `.gitignore` (including `.DS_Store`, Python caches, secrets/env files, or the local reference PDFs in `context/`).
