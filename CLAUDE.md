# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
python3 -m pytest test_in_memory_fs.py -q                  # run all tests
python3 -m pytest test_in_memory_fs.py -k <pattern> -q     # run a single test / class
```

Uses the project venv at `.venv/` (pytest is installed there). No build or lint step; zero third-party runtime dependencies.

## Architecture

The project is an in-memory file system MVP. Read in this order:

- `inmemoryfilesystem.md` — the original spec.
- `DESIGN.md` — the reviewed design doc; **this is the source of truth**. It deliberately departs from the spec in one place (§2.1): a single unified tree instead of a global flat file map. Update DESIGN.md when changing behavior.
- `in_memory_fs.py` — the implementation. `File` and `Folder` nodes in one tree; each folder holds children in a `dict[str, Node]`.
- `test_in_memory_fs.py` — pytest suite mirroring DESIGN.md §7.2.

### Invariants to preserve

- **Two-phase atomicity** (DESIGN.md §4): every mutating method does read-only validation first (all failures raise there), then commits via a single pointer operation (one dict assignment/deletion, or the three-line move swap). Never interleave validation with mutation.
- `create_folder` builds missing levels as a detached chain, then links it with one assignment — no level-by-level insertion into the live tree.
- `delete_folder` is a single `del parent.children[name]`; no recursive traversal — GC reclaims the subtree (nodes form parent/child reference cycles, so it's the cyclic collector).
- `move_folder_to_folder` must keep the cycle check (walk destination's parent chain; reject if source appears).
- Errors are the typed hierarchy under `FileSystemError`; tests assert exact exception types.

### Scope notes

- Single-threaded, single-user by design; no concurrency, persistence, metadata, or overwrite-on-move (see DESIGN.md §1.3 and open questions in §6).
- `main.py` is unrelated PyCharm boilerplate.
