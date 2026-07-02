"""Tests for the in-memory file system MVP. Coverage plan: DESIGN.md §7.2."""

import pytest

from in_memory_fs import (
    AlreadyExistsError,
    FileSystem,
    InvalidMoveError,
    InvalidPathError,
    NotAFileError,
    NotAFolderError,
    NotFoundError,
)


@pytest.fixture
def fs():
    return FileSystem()


# ----------------------------------------------------------------------
# Happy paths
# ----------------------------------------------------------------------


class TestFileOperations:
    def test_create_and_read_file(self, fs):
        fs.create_file("hello.txt", "hello world")
        assert fs.read_file("hello.txt") == "hello world"

    def test_create_file_default_empty_content(self, fs):
        fs.create_file("empty.txt")
        assert fs.read_file("empty.txt") == ""

    def test_create_file_in_nested_folder(self, fs):
        fs.create_folder("a/b")
        fs.create_file("a/b/note.txt", "nested")
        assert fs.read_file("a/b/note.txt") == "nested"

    def test_same_filename_in_different_folders(self, fs):
        fs.create_folder("a")
        fs.create_folder("b")
        fs.create_file("a/same.txt", "in a")
        fs.create_file("b/same.txt", "in b")
        assert fs.read_file("a/same.txt") == "in a"
        assert fs.read_file("b/same.txt") == "in b"

    def test_delete_file(self, fs):
        fs.create_file("gone.txt", "x")
        fs.delete_file("gone.txt")
        assert not fs.exists("gone.txt")

    def test_recreate_after_delete(self, fs):
        fs.create_file("f.txt", "v1")
        fs.delete_file("f.txt")
        fs.create_file("f.txt", "v2")
        assert fs.read_file("f.txt") == "v2"


class TestCreateFolder:
    def test_create_single_folder(self, fs):
        fs.create_folder("docs")
        assert fs.exists("docs")
        assert fs.list_folder("docs") == []

    def test_create_multi_level_in_one_call(self, fs):
        fs.create_folder("a/b/c")
        assert fs.exists("a")
        assert fs.exists("a/b")
        assert fs.exists("a/b/c")

    def test_create_extends_existing_prefix(self, fs):
        fs.create_folder("a/b")
        fs.create_file("a/b/keep.txt", "keep")
        fs.create_folder("a/b/c/d")
        assert fs.exists("a/b/c/d")
        # pre-existing content is untouched
        assert fs.read_file("a/b/keep.txt") == "keep"


class TestDeleteFolder:
    def test_delete_folder_removes_whole_subtree(self, fs):
        fs.create_folder("a/b/c")
        fs.create_file("a/b/f.txt", "x")
        fs.delete_folder("a")
        assert not fs.exists("a")
        assert not fs.exists("a/b")
        assert not fs.exists("a/b/c")
        assert not fs.exists("a/b/f.txt")

    def test_delete_nested_folder_keeps_ancestors(self, fs):
        fs.create_folder("a/b/c")
        fs.delete_folder("a/b")
        assert fs.exists("a")
        assert not fs.exists("a/b")


class TestMoveFile:
    def test_move_file_to_folder(self, fs):
        fs.create_file("f.txt", "content")
        fs.create_folder("dest")
        fs.move_file_to_folder("f.txt", "dest")
        assert not fs.exists("f.txt")
        assert fs.read_file("dest/f.txt") == "content"

    def test_move_file_out_of_nested_folder(self, fs):
        fs.create_folder("a/b")
        fs.create_file("a/b/f.txt", "deep")
        fs.move_file_to_folder("a/b/f.txt", "/")
        assert fs.read_file("f.txt") == "deep"
        assert fs.list_folder("a/b") == []


class TestMoveFolder:
    def test_move_folder_to_folder(self, fs):
        fs.create_folder("src/inner")
        fs.create_file("src/inner/f.txt", "payload")
        fs.create_folder("dest")
        fs.move_folder_to_folder("src", "dest")
        assert not fs.exists("src")
        assert fs.exists("dest/src/inner")
        assert fs.read_file("dest/src/inner/f.txt") == "payload"

    def test_move_folder_to_root(self, fs):
        fs.create_folder("a/b")
        fs.move_folder_to_folder("a/b", "/")
        assert fs.exists("b")
        assert not fs.exists("a/b")

    def test_moved_folder_parent_updated(self, fs):
        # after a move, paths through the new parent fully work (parent
        # pointer correctness is observable via a follow-up move)
        fs.create_folder("x/y")
        fs.create_folder("z")
        fs.move_folder_to_folder("x/y", "z")
        fs.move_folder_to_folder("z/y", "x")
        assert fs.exists("x/y")


# ----------------------------------------------------------------------
# Error paths (DESIGN.md §3.1 table)
# ----------------------------------------------------------------------


class TestErrorCases:
    def test_create_file_parent_missing(self, fs):
        with pytest.raises(NotFoundError):
            fs.create_file("missing/f.txt", "x")

    def test_create_file_parent_is_file(self, fs):
        fs.create_file("f.txt")
        with pytest.raises((NotAFolderError, NotFoundError)):
            fs.create_file("f.txt/child.txt", "x")

    def test_create_file_name_taken_by_file(self, fs):
        fs.create_file("f.txt", "old")
        with pytest.raises(AlreadyExistsError):
            fs.create_file("f.txt", "new")
        assert fs.read_file("f.txt") == "old"

    def test_create_file_name_taken_by_folder(self, fs):
        fs.create_folder("x")
        with pytest.raises(AlreadyExistsError):
            fs.create_file("x", "content")

    def test_delete_file_missing(self, fs):
        with pytest.raises(NotFoundError):
            fs.delete_file("nope.txt")

    def test_delete_file_on_folder(self, fs):
        fs.create_folder("d")
        with pytest.raises(NotAFileError):
            fs.delete_file("d")

    def test_read_file_missing(self, fs):
        with pytest.raises(NotFoundError):
            fs.read_file("nope.txt")

    def test_read_file_on_folder(self, fs):
        fs.create_folder("d")
        with pytest.raises(NotAFileError):
            fs.read_file("d")

    def test_create_folder_already_exists(self, fs):
        fs.create_folder("a/b")
        with pytest.raises(AlreadyExistsError):
            fs.create_folder("a/b")

    def test_create_folder_blocked_by_file(self, fs):
        fs.create_file("f.txt")
        with pytest.raises(NotAFolderError):
            fs.create_folder("f.txt/sub")

    def test_delete_folder_missing(self, fs):
        with pytest.raises(NotFoundError):
            fs.delete_folder("nope")

    def test_delete_folder_on_file(self, fs):
        fs.create_file("f.txt")
        with pytest.raises(NotAFolderError):
            fs.delete_folder("f.txt")

    def test_delete_root_forbidden(self, fs):
        with pytest.raises(InvalidMoveError):
            fs.delete_folder("/")

    def test_move_file_source_missing(self, fs):
        fs.create_folder("dest")
        with pytest.raises(NotFoundError):
            fs.move_file_to_folder("nope.txt", "dest")

    def test_move_file_source_is_folder(self, fs):
        fs.create_folder("src")
        fs.create_folder("dest")
        with pytest.raises(NotAFileError):
            fs.move_file_to_folder("src", "dest")

    def test_move_file_dest_missing(self, fs):
        fs.create_file("f.txt")
        with pytest.raises(NotFoundError):
            fs.move_file_to_folder("f.txt", "nope")

    def test_move_file_dest_is_file(self, fs):
        fs.create_file("f.txt")
        fs.create_file("g.txt")
        with pytest.raises(NotAFolderError):
            fs.move_file_to_folder("f.txt", "g.txt")

    def test_move_folder_source_is_file(self, fs):
        fs.create_file("f.txt")
        fs.create_folder("dest")
        with pytest.raises(NotAFolderError):
            fs.move_folder_to_folder("f.txt", "dest")

    def test_move_root_forbidden(self, fs):
        fs.create_folder("dest")
        with pytest.raises(InvalidMoveError):
            fs.move_folder_to_folder("/", "dest")

    def test_move_folder_into_itself(self, fs):
        fs.create_folder("a")
        with pytest.raises(InvalidMoveError):
            fs.move_folder_to_folder("a", "a")

    def test_move_folder_into_own_descendant(self, fs):
        fs.create_folder("a/b/c")
        with pytest.raises(InvalidMoveError):
            fs.move_folder_to_folder("a", "a/b/c")


# ----------------------------------------------------------------------
# Atomicity-specific (DESIGN.md §7.2)
# ----------------------------------------------------------------------


class TestAtomicity:
    def test_failed_create_folder_leaves_no_partial_levels(self, fs):
        # a exists, a/b is a FILE: create_folder("a/b/c") must fail and
        # must not create anything new under a.
        fs.create_folder("a")
        fs.create_file("a/b", "i am a file")
        before = fs.list_folder("a")
        with pytest.raises(NotAFolderError):
            fs.create_folder("a/b/c")
        assert fs.list_folder("a") == before
        assert fs.read_file("a/b") == "i am a file"

    def test_failed_move_file_leaves_tree_unchanged(self, fs):
        fs.create_file("f.txt", "source")
        fs.create_folder("dest")
        fs.create_file("dest/f.txt", "occupied")
        with pytest.raises(AlreadyExistsError):
            fs.move_file_to_folder("f.txt", "dest")
        assert fs.read_file("f.txt") == "source"
        assert fs.read_file("dest/f.txt") == "occupied"

    def test_failed_move_folder_leaves_tree_unchanged(self, fs):
        fs.create_folder("src/inner")
        fs.create_folder("dest/src")
        with pytest.raises(AlreadyExistsError):
            fs.move_folder_to_folder("src", "dest")
        assert fs.exists("src/inner")
        assert fs.list_folder("dest/src") == []

    def test_cyclic_move_leaves_tree_unchanged(self, fs):
        fs.create_folder("a/b")
        with pytest.raises(InvalidMoveError):
            fs.move_folder_to_folder("a", "a/b")
        assert fs.exists("a/b")
        assert fs.list_folder("a") == ["b"]
        assert fs.list_folder("/") == ["a"]


# ----------------------------------------------------------------------
# Edge cases: paths and root
# ----------------------------------------------------------------------


class TestPathsAndRoot:
    def test_leading_slash_equivalent(self, fs):
        fs.create_folder("/a/b")
        assert fs.exists("a/b")
        fs.create_file("/a/b/f.txt", "x")
        assert fs.read_file("a/b/f.txt") == "x"

    def test_root_always_exists(self, fs):
        assert fs.exists("/")
        assert fs.exists("")
        assert fs.list_folder("/") == []

    def test_create_folder_at_root_path_rejected(self, fs):
        with pytest.raises(AlreadyExistsError):
            fs.create_folder("/")

    def test_create_file_at_root_path_rejected(self, fs):
        with pytest.raises(InvalidPathError):
            fs.create_file("/", "x")

    @pytest.mark.parametrize("bad", ["a//b", "a/./b", "a/../b", "//", "./a"])
    def test_malformed_paths_rejected(self, fs, bad):
        with pytest.raises(InvalidPathError):
            fs.create_folder(bad)

    def test_exists_false_for_missing(self, fs):
        assert not fs.exists("nope")
        assert not fs.exists("a/b/c")

    def test_list_folder_contents_sorted(self, fs):
        fs.create_folder("d")
        fs.create_file("d/z.txt")
        fs.create_file("d/a.txt")
        fs.create_folder("d/m")
        assert fs.list_folder("d") == ["a.txt", "m", "z.txt"]