# Suscine agent workflow

- Work on a feature branch. Run `uv run pytest -q`, `uv run ruff check .` and `uv run ruff format --check .` locally before pushing. Test the affected user flow.
- Use only the owner's existing Git identity and authenticated GitHub account. Check the author and committer against Git configuration. Never override identity, switch accounts, add co-authors or append attribution trailers.
- Push tested feature branches and open a pull request targeting main. Never force push or push directly to main.
- Leave review and merge to the owner. Never approve a PR, enable auto-merge, merge, bypass branch protections or delete a repository by any interface.
- Database CLI access is read-only. Never issue manual INSERT, UPDATE, REPLACE, DELETE, DROP, TRUNCATE, imports or equivalent mutations via a database shell, script or alternate tool. Do not remove database files. Implement writes through the application's storage API and exercise them with isolated temporary test databases.
- Keep databases, local captures, generated previews, credentials and notebook response outputs out of Git.
