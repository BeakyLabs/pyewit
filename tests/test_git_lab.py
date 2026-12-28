"""Ambient Git and redirected fixtures must never change a sibling checkout."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import git_lab
from git_lab import git


class Boundaries(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.parent = self.root / "caller"
        self.parent.mkdir()
        git_lab.initialize(self.parent)
        self.child = self.root / "child"
        self.child.mkdir()

    def test_inherited_paths_and_config(self):
        admin = self.parent / ".git"
        poisoned = {
            "GIT_DIR": str(admin),
            "GIT_COMMON_DIR": str(admin),
            "GIT_WORK_TREE": str(self.parent),
            "GIT_INDEX_FILE": str(admin / "index"),
            "GIT_OBJECT_DIRECTORY": str(admin / "objects"),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "caller",
            "GIT_CONFIG_GLOBAL": str(admin / "config"),
        }
        original = (admin / "config").read_bytes()
        with patch.dict(os.environ, poisoned):
            git_lab.initialize(self.child)
            git(self.child, "config", "user.name", "child")
            (self.child / "example").write_text("only here")
            git(self.child, "add", "example")
            self.assertEqual(git(self.child, "config", "user.name"), "child")
            self.assertEqual(os.environ["GIT_DIR"], str(admin))
        self.assertEqual((admin / "config").read_bytes(), original)
        self.assertFalse((admin / "index").exists())
        self.assertEqual(git(self.child, "ls-files"), "example")

    def test_refuse_redirects(self):
        git_lab.initialize(self.child)
        with self.assertRaises(RuntimeError):
            git_lab.initialize(self.child)
        for name in ("index", "config.worktree", "commondir"):
            with self.subTest(name=name):
                path = self.child / ".git" / name
                path.symlink_to(self.parent / ".git" / name)
                with self.assertRaises(RuntimeError):
                    git_lab.verify(self.child)
                path.unlink()
        (self.child / ".git/objects/info/alternates").write_text(
            str(self.parent / ".git/objects")
        )
        with self.assertRaises(RuntimeError):
            git_lab.verify(self.child)

    def test_refuse_other_push_destination(self):
        remote = self.root / "remote.git"
        git(self.root, "init", "-q", "--bare", str(remote))
        git_lab.initialize(self.child)
        git(self.child, "remote", "add", "origin", str(remote))
        git_lab.destination(self.child, remote)
        git(self.child, "remote", "set-url", "--push", "origin", str(self.parent))
        with self.assertRaises(RuntimeError):
            git_lab.destination(self.child, remote)
