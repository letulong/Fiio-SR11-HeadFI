# Contributing to FiiO SR11 ZenStream

Thank you for your interest in contributing to the **FiiO SR11 ZenStream Custom Firmware** project! We welcome code contributions, documentation improvements, audio optimizations, and hardware compatibility testing.

---

## Development Workflow

1. **Fork & Clone:**
   ```bash
   git clone https://github.com/letulong/FiiO-SR11-ZenStream.git
   cd FiiO-SR11-ZenStream
   ```

2. **Branch Naming Convention:**
   - Features: `feat/feature-name`
   - Bug fixes: `fix/bug-description`
   - Documentation: `docs/topic-name`
   - Optimization: `perf/optimization-target`

3. **Line Endings:**
   Ensure your git client respects `.gitattributes` (LF line endings for all shell, Python, and web files):
   ```bash
   git config core.autocrlf false
   ```

---

## Code Standards & Safety Contracts

All contributions must adhere to our zero-slop, fail-closed safety contracts:
- **No `eval` in Shell/CGI:** Mutating parameters in `src/www/cgi-bin/api.cgi` must use safe parameter parsing. Never invoke `eval`.
- **Truthful Telemetry:** Never hardcode CPU frequencies, memory numbers, or bit-perfect claims. Telemetry must report actual hardware states or `unknown`.
- **Low-Memory Discipline:** FiiO SR11 has 88MB–128MB of RAM. Avoid memory leaks, excessive buffer sizes, or unneeded background processes.
- **SQLite WAL Safety:** Database queries touching `.fiio/db/song.db` must use WAL-safe connection patterns and avoid locking out the MPD player thread.

---

## Running Automated Verification Tests

Before submitting a Pull Request, you **must run the full test suite** locally:

```bash
# Install test requirements
pip install -r requirements-test.txt

# Run full unittest suite
python -m unittest discover -s tests -v

# Verify manifest and OTA packaging
python tools/verify_manifest.py
python tools/verify_ota_zip.py
```

All 79+ unit tests must pass (`100% OK`).

---

## Submitting Pull Requests

1. Provide a clear, structured summary of your changes.
2. Link any related issues (e.g. `Fixes #12`).
3. Confirm that all local tests pass and shell syntax check (`sh -n`) succeeds.
4. Keep PRs focused on a single topic or fix to allow quick review.
