"""In-memory file system (MVP).

Design: see DESIGN.md. Single unified tree; files are leaf nodes, each folder
keeps its children in a dict (name -> node). Every mutating operation follows
a two-phase pattern: pure read-only validation first, then a commit collapsed
into a single pointer operation on the main tree, so a failure can never leave
a half-applied state behind.
"""

from __future__ import annotations


class FileSystemError(Exception):
    """Base class for all file system errors."""


class InvalidPathError(FileSystemError):
    """Malformed path (empty segment, '.', '..', or non-string)."""


class NotFoundError(FileSystemError):
    """Path does not exist."""


class AlreadyExistsError(FileSystemError):
    """Name already taken at the destination."""


class NotAFileError(FileSystemError):
    """Expected a file, found a folder."""


class NotAFolderError(FileSystemError):
    """Expected a folder, found a file."""


class InvalidMoveError(FileSystemError):
    """Cycle-creating move, or operating on the root where forbidden."""


class Node:
    def __init__(self, name: str, parent: "Folder | None"):
        self.name = name
        self.parent = parent


class File(Node):
    def __init__(self, name: str, parent: "Folder | None", content: str = ""):
        super().__init__(name, parent)
        self.content = content


class Folder(Node):
    def __init__(self, name: str, parent: "Folder | None"):
        super().__init__(name, parent)
        self.children: dict[str, Node] = {}


class FileSystem:
    def __init__(self):
        self._root = Folder("", None)

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _split(path: str) -> list[str]:
        """Normalize a path into segments. [] means the root."""
        if not isinstance(path, str):
            raise InvalidPathError(f"path must be a string, got {type(path).__name__}")
        raw = path[1:] if path.startswith("/") else path
        if raw == "":
            return []
        parts = raw.split("/")
        for part in parts:
            if part == "" or part in (".", ".."):
                raise InvalidPathError(f"invalid path segment {part!r} in {path!r}")
        return parts

    def _lookup(self, path: str) -> Node:
        node: Node = self._root
        for part in self._split(path):
            if not isinstance(node, Folder) or part not in node.children:
                raise NotFoundError(f"path not found: {path!r}")
            node = node.children[part]
        return node

    def _lookup_folder(self, path: str) -> Folder:
        node = self._lookup(path)
        if not isinstance(node, Folder):
            raise NotAFolderError(f"not a folder: {path!r}")
        return node

    def _lookup_file(self, path: str) -> File:
        node = self._lookup(path)
        if not isinstance(node, File):
            raise NotAFileError(f"not a file: {path!r}")
        return node

    # ------------------------------------------------------------------
    # File operations
    # ------------------------------------------------------------------

    def create_file(self, path: str, content: str = "") -> None:
        parts = self._split(path)
        if not parts:
            raise InvalidPathError("cannot create a file at the root path")
        # Phase 1: validate
        parent_path = "/".join(parts[:-1])
        name = parts[-1]
        parent = self._lookup_folder(parent_path)
        if name in parent.children:
            raise AlreadyExistsError(f"name already taken: {path!r}")
        # Phase 2: commit (single dict assignment)
        parent.children[name] = File(name, parent, content)

    def delete_file(self, path: str) -> None:
        # Phase 1: validate
        node = self._lookup_file(path)
        # Phase 2: commit (single dict deletion)
        del node.parent.children[node.name]

    def read_file(self, path: str) -> str:
        return self._lookup_file(path).content

    # ------------------------------------------------------------------
    # Folder operations (all atomic)
    # ------------------------------------------------------------------

    def create_folder(self, path: str) -> None:
        """Create every missing level of `path` in one atomic operation.

        Missing segments are built as a detached (dummy) chain outside the
        main tree; only after full construction is the chain linked in with
        a single dict assignment.
        """
        parts = self._split(path)
        if not parts:
            raise AlreadyExistsError("the root folder always exists")
        # Phase 1: walk to the deepest existing folder (the anchor),
        # verifying no segment is blocked by a file.
        anchor = self._root
        i = 0
        while i < len(parts):
            child = anchor.children.get(parts[i])
            if child is None:
                break
            if not isinstance(child, Folder):
                blocked = "/".join(parts[: i + 1])
                raise NotAFolderError(f"path blocked by a file: {blocked!r}")
            anchor = child
            i += 1
        if i == len(parts):
            raise AlreadyExistsError(f"folder already exists: {path!r}")
        # Phase 2a: build the detached dummy chain (invisible to the main tree).
        head = Folder(parts[i], anchor)
        tail = head
        for name in parts[i + 1:]:
            node = Folder(name, tail)
            tail.children[name] = node
            tail = node
        # Phase 2b: commit — a single link makes the whole chain visible.
        anchor.children[head.name] = head

    def delete_folder(self, path: str) -> None:
        """Detach the folder's subtree from its parent in one pointer removal.

        The orphaned subtree is reclaimed by the garbage collector; no
        recursive traversal is performed. (Nodes form reference cycles via
        parent back-pointers, so reclamation is done by CPython's cyclic GC.)
        """
        # Phase 1: validate
        if not self._split(path):
            raise InvalidMoveError("cannot delete the root folder")
        node = self._lookup_folder(path)
        # Phase 2: commit (single dict deletion detaches the whole subtree)
        del node.parent.children[node.name]

    def move_file_to_folder(self, file_path: str, dest_folder_path: str) -> None:
        # Phase 1: validate
        src = self._lookup_file(file_path)
        dest = self._lookup_folder(dest_folder_path)
        if src.name in dest.children:
            raise AlreadyExistsError(
                f"destination already has a node named {src.name!r}"
            )
        # Phase 2: commit
        del src.parent.children[src.name]
        dest.children[src.name] = src
        src.parent = dest

    def move_folder_to_folder(self, folder_path: str, dest_folder_path: str) -> None:
        # Phase 1: validate
        if not self._split(folder_path):
            raise InvalidMoveError("cannot move the root folder")
        src = self._lookup_folder(folder_path)
        dest = self._lookup_folder(dest_folder_path)
        # Cycle check: walk from dest up to the root; reject if src is on the way.
        ancestor: Folder | None = dest
        while ancestor is not None:
            if ancestor is src:
                raise InvalidMoveError(
                    f"cannot move {folder_path!r} into itself or its own subtree"
                )
            ancestor = ancestor.parent
        if src.name in dest.children:
            raise AlreadyExistsError(
                f"destination already has a node named {src.name!r}"
            )
        # Phase 2: commit
        del src.parent.children[src.name]
        dest.children[src.name] = src
        src.parent = dest

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def list_folder(self, path: str) -> list[str]:
        return sorted(self._lookup_folder(path).children)

    def exists(self, path: str) -> bool:
        try:
            self._lookup(path)
            return True
        except NotFoundError:
            return False