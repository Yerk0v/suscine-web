# Suscine agent workflow

- Work on a feature branch. Run `uv run pytest -q`, `uv run ruff check .` and `uv run ruff format --check .` locally before pushing. Test the affected user flow.
- Use only the owner's existing Git identity and authenticated GitHub account. Check the author and committer against Git configuration. Never override identity, switch accounts, add co-authors or append attribution trailers.
- Push tested topic branches and open a pull request. Until the first release initializes develop, target main. After that, branch from and target develop for normal work. Use temporary release/X.Y.Z branches from develop and hotfix/* branches from main for PRs to main. Target release fixes at their release branch and synchronize main back to develop through a PR.
- Never force push or push directly to main or develop. Leave release publication and branch initialization to the owner unless explicitly authorized. See [branches and releases](docs/releases.md).
- Leave review and merge to the owner. Never approve a PR, enable auto-merge, merge, bypass branch protections or delete a repository by any interface.
- Database CLI access is read-only. Never issue manual INSERT, UPDATE, REPLACE, DELETE, DROP, TRUNCATE, imports or equivalent mutations via a database shell, script or alternate tool. Do not remove database files. Implement writes through the application's storage API and exercise them with isolated temporary test databases.
- Keep databases, local captures, generated previews, credentials and notebook response outputs out of Git.

## Commit messages and pull request titles

Follow [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) for every new commit, including commits made through the GitHub connector. Use the same format for PR titles so the owner can reuse them for squash merges.

- Write `type(scope): description` or `type: description`. Use a short imperative description and an optional scope naming the affected area.
- Use `feat` for new functionality and `fix` for bug fixes. Common additional types include `docs`, `test`, `refactor`, `perf`, `build`, `ci` and `chore`.
- Mark breaking changes with `!` before the colon or a `BREAKING CHANGE: description` footer. Explain the migration in the commit body or footer. Separate the header, optional body and optional footer block with blank lines.
- Check each commit subject before pushing and the PR title before opening the PR. Preserve the owner's identity and no-co-author rule.

Examples from Suscine

- `feat(api): serve confirmed schedules from SQLite`
- `fix(browser): recognize today's date after midnight`
- `docs(workflow): document the review process`
