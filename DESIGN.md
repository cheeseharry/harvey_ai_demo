# In-Memory File System — MVP Detailed Design

> Status: reviewed — storage model and delete_folder strategy approved (2026-07-02)
> Source spec: [inmemoryfilesystem.md](inmemoryfilesystem.md)
> Implementation language: Python 3 (single module `in_memory_fs.py` + tests)

---

## 1. Goals and Scope

### 1.1 Functional requirements (from spec)
- Users can create/delete **files**; file content is a plain string (text only).
- Users can create/delete **folders**, including creating a multi-level path in one call (e.g. `a/b/c`).
- Users can move a file into another folder, and move a folder into another folder.
- **All folder operations must be atomic**: they either take full effect or no effect at all — a failure must never leave a half-applied state behind.

### 1.2 Non-functional requirements (from spec)
- Single thread, no concurrency, single user.
- Multiple files and folders supported.
- Data lives in memory only; everything is lost on process exit (no persistence).

### 1.3 Explicitly out of scope
- Concurrency control / locking.
- Permissions, ownership, timestamps, or other metadata.
- Partial reads/writes (seek/append), binary files.
- Symbolic or hard links.
- Persistence, snapshots, journaling.
- Rename — achievable indirectly via move; not a separate MVP API.

---

## 2. Core Data Model

### 2.1 A contradiction in the spec's storage proposal (resolved: unified tree — approved in review)

The spec proposes two storage structures:

```
map<string, Object> files = <filename, file>     # flat global file table
node<parent_node, List<node> child_node> folders # folder tree
```

Keeping files in a **global flat map** while folders live in a **separate tree** causes two problems:

1. Two different folders could not contain files with the same name (global filename collision) — this breaks normal file-system semantics.
2. `delete_folder` / `move_folder` would need an extra sweep over the flat map to find and fix up every affected file — exactly the kind of multi-step mutation that undermines the "single operation, naturally atomic" goal.

**Design decision (approved): use one unified tree.** Files and folders are both nodes in the same tree; files are leaves. Each folder node holds its children in a `dict[str, Node]` (name → node). This is still the spec's `map<string, Object>` idea — the map just lives inside each folder instead of being one global table.

> If reviewers want O(1) lookup by full path, a `dict[full_path, Node]` index can be layered on in v2. For the MVP, walking the tree level by level (O(path depth)) is sufficient.

### 2.2 Node definitions

```python
class Node:                      # abstract base
    name: str
    parent: Folder | None        # None only for the root

class File(Node):
    content: str                 # plain text

class Folder(Node):
    children: dict[str, Node]    # name -> child node (file or folder)
```

Key points:

- **`children` is a dict, not a list** (the spec says `List<node>`): lookup-by-name and duplicate prevention are the hottest operations; a dict gives O(1) lookup and enforces "unique names within a folder" for free.
- Files and folders **share one namespace** within a folder: `a/b` cannot be both a file and a folder.
- The root is a special `Folder(name="", parent=None)` owned by the `FileSystem` object.

### 2.3 Path conventions

- Paths are `/`-separated strings, e.g. `a/b/c`; a leading `/` is optional (`/a/b/c` ≡ `a/b/c`) and normalized away internally.
- No support for `.`, `..`, or empty segments (`a//b`) — these raise `InvalidPathError` immediately.
- A valid name is non-empty and contains no `/`. No further character restrictions in the MVP.

---

## 3. Public API

A single entry-point class `FileSystem`; every method takes string paths:

```python
class FileSystem:
    # File operations
    def create_file(self, path: str, content: str = "") -> None: ...
    def delete_file(self, path: str) -> None: ...
    def read_file(self, path: str) -> str: ...          # helper, for verification/tests

    # Folder operations (all atomic)
    def create_folder(self, path: str) -> None: ...      # mkdir -p semantics
    def delete_folder(self, path: str) -> None: ...      # detaches the subtree from its parent; GC reclaims it (no recursive traversal)
    def move_file_to_folder(self, file_path: str, dest_folder_path: str) -> None: ...
    def move_folder_to_folder(self, folder_path: str, dest_folder_path: str) -> None: ...

    # Helpers
    def list_folder(self, path: str) -> list[str]: ...   # for verification/tests
    def exists(self, path: str) -> bool: ...
```

### 3.1 Semantics and error cases per operation

| Operation | Success semantics | Failure cases (all raise; state untouched) |
|---|---|---|
| `create_file(p, content)` | Creates the file under an existing parent folder | Parent folder missing / name already taken (by a file or a folder) |
| `delete_file(p)` | Removes the file from its parent's children | Path missing / path is a folder |
| `create_folder("a/b/c")` | Creates every missing level in one call (mkdir -p) | Some segment already exists as a **file** / target already fully exists as a folder (reviewable — could instead be an idempotent no-op, see §6-Q1) |
| `delete_folder(p)` | Detaches the subtree from its parent in one pointer removal; the orphaned subtree is reclaimed by GC (no recursive traversal) | Path missing / path is a file / attempt to delete the root |
| `move_file_to_folder(f, d)` | Detaches the file from its parent and attaches it under the destination, name unchanged | Source missing or not a file / destination missing or not a folder / destination already has a node with that name |
| `move_folder_to_folder(s, d)` | Re-attaches the whole subtree under the destination | Same as above, plus: **destination is the source itself or a descendant of the source** (moving a folder into itself would create a cycle) |

Error types (all subclass `FileSystemError`):

```python
class FileSystemError(Exception): ...
class InvalidPathError(FileSystemError): ...      # malformed path
class NotFoundError(FileSystemError): ...         # path does not exist
class AlreadyExistsError(FileSystemError): ...    # name already taken
class NotAFileError(FileSystemError): ...         # expected a file, found a folder
class NotAFolderError(FileSystemError): ...       # expected a folder, found a file
class InvalidMoveError(FileSystemError): ...      # cycle-creating move / deleting root, etc.
```

---

## 4. Atomicity Design (the core of this doc)

In a single-threaded environment there is no concurrent-visibility problem, so atomicity really means: **if an operation discovers an error mid-way, it must not leave partial modifications behind.** The strategy is one uniform two-phase pattern:

> **Phase 1 — pure validation (read-only):** resolve paths and check every precondition; any problem raises here, before any state has been touched.
> **Phase 2 — single-point commit:** collapse all mutation into **one** dict assignment/deletion on the main tree, which is inherently indivisible.

How each operation maps onto this pattern:

### 4.1 `create_folder("a/b/c")` — dummy subtree + single link (the spec's mandated approach)

1. Walk down the path and find the **deepest already-existing folder** (call it `anchor`), verifying along the way that no segment is blocked by a file.
2. Build the missing segments as a detached chain (the dummy subtree) **outside the main tree**: `Folder(x) → Folder(y) → ...` with parent/children pointers fully wired, but invisible to `anchor`.
3. Once construction fully succeeds, perform the single write into the main tree: `anchor.children[first_missing] = dummy_head`.

If building the detached chain throws (it shouldn't — it's pure object construction), the main tree is untouched. The link itself is one statement, so there is no intermediate state where `a/b` exists but `c` does not.

### 4.2 `delete_folder(p)` — single detach

After validation, execute `del target.parent.children[target.name]`. The entire subtree leaves the main tree in that one operation and is reclaimed by Python's GC. No bottom-up node-by-node deletion is needed. (Approved in review: pointer detach + GC is the mandated strategy, not recursive removal.)

> Implementation note: the detached subtree contains reference cycles (`child.parent` ↔ `parent.children[name]`), so plain reference counting alone won't free it immediately — CPython's cyclic garbage collector reclaims it. This is transparent to callers and requires no action; it just explains why memory release may not be instantaneous.

### 4.3 `move_*` — validate, then a short pointer swap

1. Phase 1 validation: source/destination existence, types, name collision; for `move_folder_to_folder`, additionally run a **cycle check** — walk from the destination folder up its `parent` chain to the root, and reject with `InvalidMoveError` if the source node appears on the way.
2. Phase 2 commit:
   ```python
   del src.parent.children[src.name]
   dest.children[src.name] = src
   src.parent = dest
   ```
   Nothing between these three lines can fail (every failure condition was eliminated in Phase 1), so under the single-threaded model this is effectively atomic.

> Note: the spec only requires atomicity for folder APIs, but `create_file` / `delete_file` are implemented with the same pattern and get the same guarantee at zero extra cost.

---

## 5. Complexity

| Operation | Time | Notes |
|---|---|---|
| Path resolution / validation for create, delete, move | O(D), D = path depth | O(1) dict lookup per level |
| `delete_folder` | O(1) detach + GC | No subtree traversal needed |
| Cycle check in `move_folder_to_folder` | O(D) | Walk up the parent chain |
| Space | O(total node count) | One object per file/folder |

---

## 6. Open Questions for Review

1. **`create_folder` idempotency:** when the target folder already fully exists, should we raise `AlreadyExistsError` (current design — more explicit) or silently succeed like `mkdir -p`?
2. **Deleting a non-empty folder:** the current design allows it (the spec requires subfolders to be deleted together). Confirm whether a `must_be_empty` safety option is wanted — MVP tentatively says no.
3. **Helper APIs** (`read_file` / `list_folder` / `exists`) are not in the spec, but without them the system's behavior cannot be verified. Recommend keeping them.
4. **Name collision on move:** current design rejects (raises) rather than overwriting. Confirm there is no overwrite requirement.

---

## 7. Deliverables and Test Plan

### 7.1 Deliverables
- `in_memory_fs.py`: `Node` / `File` / `Folder` / `FileSystem` / exception hierarchy; zero third-party dependencies.
- `test_in_memory_fs.py`: pytest suite.

### 7.2 Test coverage
- **Happy paths:** create/read/delete a file; `create_folder("a/b/c")` creating three levels at once; recursive delete; both move operations.
- **Error paths:** every failure case in the §3.1 table, each asserting the correct exception type.
- **Atomicity-specific:**
  - `create_folder("a/b/c")` where `a/b` is a **file**: after the failure, assert that nothing new appeared under `a`;
  - move with a name collision at the destination: after the failure, assert the source is still in place and the destination unchanged;
  - `move_folder_to_folder("a", "a/b")`: assert `InvalidMoveError` is raised and the tree is unchanged.
- **Edge cases:** root-directory operations (deleting/moving the root is forbidden), path normalization (`/a/b` vs `a/b`), malformed paths (empty string, `a//b`, `.`/`..`).
