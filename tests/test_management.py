"""Management operates only on isolated XDG fixtures, never a live desktop."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_catalog
from fm_action_kit.management import load_ownership, locations, plan
from fm_action_kit.management.files import (
    ManagementError,
    Snapshot,
    locked,
    read_snapshot,
    write_change,
)
from fm_action_kit.management.transaction import apply
from fm_action_kit.management.uca import indexed, parse_document

LEGACY = b'''<?xml version="1.0" encoding="UTF-8"?>
<!-- existing user configuration -->
<actions><action custom="yes"><name>My action</name><unique-id>mine</unique-id>
<command>echo hello</command><unknown>preserve me</unknown></action>
<!-- retained -->
<action><name>Legacy without ID</name></action><unknown-root/></actions>
'''


class ManagementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {
            "HOME": str(self.root / "home"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_DATA_HOME": str(self.root / "data"),
            "XDG_STATE_HOME": str(self.root / "state"),
        })
        env.start()
        self.addCleanup(env.stop)

    def invoke(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def install(self, backend="pcmanfm-qt", *ids, dry=False, expected=0):
        args = ["install", "--backend", backend, "--allow-missing-dependencies"]
        for identity in ids or ("meld",):
            args.extend(("--action", identity))
        if dry:
            args.append("--dry-run")
        return self.invoke(*args, expected=expected)

    def test_dry_install_is_read_only_even_without_directories(self):
        for backend in ("pcmanfm-qt", "thunar"):
            out, _ = self.install(backend, "meld", dry=True)
            self.assertIn("Would create", out)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_selective_pc_install_update_uninstall_and_idempotence(self):
        loc = locations("pcmanfm-qt")
        self.install("pcmanfm-qt", "meld", "vscode-diff")
        own = load_ownership(loc)
        self.assertEqual(set(own.actions), {"meld", "vscode-diff"})
        meld = loc.target / "fm-action-kit-meld.desktop"
        original = meld.read_bytes()
        self.assertEqual(meld.read_text(), PcmanfmQtBackend().generate(
            [load_catalog().get("meld")]).artifacts[0].content)
        backups = set((loc.state / "backups").iterdir())
        out, _ = self.install("pcmanfm-qt", "meld")
        self.assertIn("No changes needed", out)
        self.assertEqual(set((loc.state / "backups").iterdir()), backups)
        unrelated = loc.target / "custom.desktop"
        unrelated.write_bytes(b"mine")
        out, _ = self.invoke("update", "--backend", loc.backend,
                             "--allow-missing-dependencies", "--dry-run")
        self.assertIn("Unchanged: meld", out)
        self.assertNotIn("open-in-emacs", out)
        self.invoke("uninstall", "--backend", loc.backend, "--action", "meld", "--dry-run")
        self.assertEqual(meld.read_bytes(), original)
        self.invoke("uninstall", "--backend", loc.backend, "--action", "meld")
        self.assertFalse(meld.exists())
        self.assertTrue((loc.target / "fm-action-kit-vscode-diff.desktop").exists())
        self.assertEqual(unrelated.read_bytes(), b"mine")
        self.assertEqual(set(load_ownership(loc).actions), {"vscode-diff"})
        self.invoke("uninstall", "--backend", loc.backend, "--all")
        self.assertEqual(load_ownership(loc).actions, {})
        self.assertEqual(list(loc.target.iterdir()), [unrelated])

    def test_pc_collision_even_identical_and_no_partial_install(self):
        loc = locations("pcmanfm-qt")
        loc.target.mkdir(parents=True)
        file = loc.target / "fm-action-kit-vscode-diff.desktop"
        content = PcmanfmQtBackend().generate([load_catalog().get("vscode-diff")]).artifacts[0].content
        file.write_text(content)
        _, err = self.install("pcmanfm-qt", "meld", "vscode-diff", expected=1)
        self.assertIn("Unmanaged action", err)
        self.assertFalse(loc.manifest.exists())
        self.assertFalse((loc.target / "fm-action-kit-meld.desktop").exists())
        self.assertEqual(file.read_text(), content)

    def test_pc_edit_refused_missing_repaired_and_removed(self):
        loc = locations("pcmanfm-qt")
        self.install()
        file = loc.target / "fm-action-kit-meld.desktop"
        original = file.read_bytes()
        file.write_bytes(b"local edit")
        out, _ = self.invoke("status", "--backend", loc.backend)
        self.assertIn("meld\tmodified", out)
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies", expected=1)
        self.invoke("uninstall", "--backend", loc.backend, "--all", expected=1)
        self.assertEqual(file.read_bytes(), b"local edit")
        file.unlink()
        out, _ = self.invoke("status", "--backend", loc.backend)
        self.assertIn("meld\tmissing", out)
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies")
        self.assertEqual(file.read_bytes(), original)
        file.unlink()
        self.invoke("uninstall", "--backend", loc.backend, "--all")
        self.assertEqual(load_ownership(loc).actions, {})

    def test_dependencies_and_strict_without_writes(self):
        with patch("fm_action_kit.management.cli.shutil.which", return_value=None):
            _, err = self.invoke("install", "--backend", "pcmanfm-qt", "--action", "meld",
                                 "--dry-run", expected=1)
            self.assertIn("missing executables: meld", err)
            self.invoke("install", "--backend", "pcmanfm-qt", "--dry-run", expected=1)
            self.invoke("install", "--backend", "pcmanfm-qt", "--strict",
                        "--allow-missing-dependencies", "--dry-run", expected=1)
        self.assertEqual(list(self.root.iterdir()), [])
        with patch("fm_action_kit.management.cli.shutil.which",
                   side_effect=lambda exe: "/bin/meld" if exe == "meld" else None):
            self.invoke("install", "--backend", "pcmanfm-qt")
        self.assertEqual(set(load_ownership(locations("pcmanfm-qt")).actions), {"meld"})

    def test_update_untracked_refused(self):
        self.invoke("update", "--backend", "pcmanfm-qt", "--action", "meld",
                    "--dry-run", expected=1)

    def test_relative_xdg_fallback_and_moved_target_refusal(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": "relative", "XDG_STATE_HOME": ""}):
            loc = locations("pcmanfm-qt")
            self.assertEqual(loc.target, self.root / "home/.local/share/file-manager/actions")
            self.assertEqual(loc.state, self.root / "home/.local/state/fm-action-kit/pcmanfm-qt")
        self.install()
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "new-data")}):
            self.install(expected=1)
            self.assertFalse((self.root / "new-data").exists())

    def test_pc_relocated_file_manager_directory(self):
        alias = self.root / "data/file-manager"
        alias.parent.mkdir()
        outside = self.root / "alt/local/share/file-manager"
        outside.mkdir(parents=True)
        alias.symlink_to(outside, target_is_directory=True)
        out, _ = self.install("pcmanfm-qt", "meld", "open-in-emacs", dry=True)
        self.assertIn(f"Target: {outside / 'actions'}", out)
        self.assertFalse((outside / "actions").exists())
        self.assertFalse((self.root / "state").exists())
        self.install("pcmanfm-qt", "meld", "open-in-emacs")
        loc = locations("pcmanfm-qt")
        self.assertEqual(loc.target, outside / "actions")
        self.assertEqual(json.loads(loc.manifest.read_text())["target"], str(loc.target))
        self.assertTrue((alias / "actions/fm-action-kit-meld.desktop").is_file())
        self.assertTrue((outside / "actions/fm-action-kit-open-in-emacs.desktop").is_file())
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies")
        self.invoke("uninstall", "--backend", loc.backend, "--all")
        self.assertTrue(alias.is_symlink())
        self.assertEqual(list(loc.target.iterdir()), [])

    def test_retargeted_link_does_not_reuse_ownership(self):
        alias = self.root / "data/file-manager"
        alias.parent.mkdir()
        first = self.root / "first"
        second = self.root / "second"
        first.mkdir()
        second.mkdir()
        alias.symlink_to(first, target_is_directory=True)
        self.install()
        alias.unlink()
        alias.symlink_to(second, target_is_directory=True)
        _, err = self.install(expected=1)
        self.assertIn("manifest does not match", err)
        self.invoke("uninstall", "--backend", "pcmanfm-qt", "--all", expected=1)
        self.assertTrue((first / "actions/fm-action-kit-meld.desktop").exists())
        self.assertEqual(list(second.iterdir()), [])

    def test_invalid_directory_links_refused_without_creating_destinations(self):
        alias = self.root / "data/file-manager"
        alias.parent.mkdir()
        missing = self.root / "missing"
        regular = self.root / "file"
        regular.write_text("keep")
        for destination in (missing, regular, alias):
            alias.symlink_to(destination)
            self.install(dry=True, expected=1)
            self.install(expected=1)
            alias.unlink()
        self.assertFalse(missing.exists())
        self.assertEqual(regular.read_text(), "keep")
        self.assertFalse((self.root / "state").exists())

    def test_readonly_relocated_directory_refused(self):
        alias = self.root / "data/file-manager"
        alias.parent.mkdir()
        outside = self.root / "readonly"
        outside.mkdir()
        outside.chmod(0o555)
        self.addCleanup(outside.chmod, 0o755)
        alias.symlink_to(outside, target_is_directory=True)
        _, err = self.install(dry=True, expected=1)
        self.assertIn("Read-only configuration directory", err)
        self.install(expected=1)
        self.assertEqual(list(outside.iterdir()), [])

    def test_relocated_thunar_and_xdg_state_base(self):
        loc = locations("thunar")
        loc.target.parent.mkdir()
        destination = self.root / "thunar-config"
        destination.mkdir()
        (destination / "uca.xml").write_bytes(LEGACY)
        loc.target.symlink_to(destination, target_is_directory=True)
        state = self.root / "private-state"
        state.mkdir()
        (self.root / "state").symlink_to(state, target_is_directory=True)
        self.install("thunar", "meld")
        resolved = locations("thunar")
        self.assertEqual(resolved.target, destination)
        self.assertEqual(resolved.state, state / "fm-action-kit/thunar")
        self.assertIn("mine", indexed(parse_document((destination / "uca.xml").read_bytes())))
        self.invoke("uninstall", "--backend", "thunar", "--all")
        self.assertEqual(set(indexed(parse_document((destination / "uca.xml").read_bytes()))), {"mine"})
        self.assertTrue(loc.target.is_symlink())
        self.assertTrue((self.root / "state").is_symlink())

    def test_kit_owned_state_symlink_and_thunar_uca_symlink_refused(self):
        loc = locations("thunar")
        loc.state.parent.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir(mode=0o700)
        loc.state.symlink_to(outside, target_is_directory=True)
        self.install("thunar", expected=1)
        self.assertEqual(list(outside.iterdir()), [])
        loc.state.unlink()
        loc.target.mkdir(parents=True)
        file = outside / "uca.xml"
        file.write_bytes(LEGACY)
        (loc.target / "uca.xml").symlink_to(file)
        self.install("thunar", expected=1)
        self.assertEqual(file.read_bytes(), LEGACY)

    def test_symlinked_and_readonly_action_files_refused(self):
        loc = locations("pcmanfm-qt")
        loc.target.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        source = outside / "desktop"
        source.write_bytes(b"immutable")
        file = loc.target / "fm-action-kit-meld.desktop"
        file.symlink_to(source)
        self.install(expected=1)
        self.assertEqual(source.read_bytes(), b"immutable")
        file.unlink()
        self.install()
        file.chmod(0o444)
        self.invoke("uninstall", "--backend", loc.backend, "--all", expected=1)
        self.assertTrue(file.exists())

    def thunar_fixture(self):
        loc = locations("thunar")
        loc.target.mkdir(parents=True)
        path = loc.target / "uca.xml"
        path.write_bytes(LEGACY)
        return loc, path

    def test_thunar_merge_split_profiles_and_exact_backup(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld", "vscode-diff")
        data = path.read_bytes()
        for snippet in (b"<!-- existing user configuration -->", b"<!-- retained -->",
                        b'custom="yes"', b"<unknown>preserve me</unknown>",
                        b"<unknown-root/>", b"Legacy without ID"):
            self.assertIn(snippet, data)
        entries = indexed(parse_document(data))
        self.assertEqual(list(entries), [
            "mine", "fm-action-kit-meld--1", "fm-action-kit-meld--2", "fm-action-kit-vscode-diff",
        ])
        self.assertEqual(set(load_ownership(loc).actions["meld"]), {
            "fm-action-kit-meld--1", "fm-action-kit-meld--2",
        })
        backup = next((loc.state / "backups").iterdir())
        self.assertEqual((backup / "0.before").read_bytes(), LEGACY)
        self.install("thunar", "meld")
        self.assertEqual(path.read_bytes(), data)
        # A catalog change from two profiles to one replaces both old IDs.
        meld = load_catalog().get("meld")
        result = ThunarBackend().generate([replace(meld, match=meld.match[:1])])
        with locked(loc.state):
            apply(loc, plan(loc, load_ownership(loc), result=result).changes)
        self.assertEqual(set(indexed(parse_document(path.read_bytes()))), {
            "mine", "fm-action-kit-meld", "fm-action-kit-vscode-diff",
        })
        self.invoke("uninstall", "--backend", "thunar", "--action", "meld")
        self.assertEqual(set(indexed(parse_document(path.read_bytes()))), {
            "mine", "fm-action-kit-vscode-diff",
        })
        self.invoke("uninstall", "--backend", "thunar", "--all")
        self.assertIn(b"Legacy without ID", path.read_bytes())
        self.assertEqual(set(indexed(parse_document(path.read_bytes()))), {"mine"})

    def test_thunar_preserves_character_reference_whitespace(self):
        loc, path = self.thunar_fixture()
        path.write_bytes(LEGACY.replace(b'custom="yes"', b'custom="a&#10;b&#9;c"')
                         .replace(b"echo hello", b"echo&#13;hello"))
        original = indexed(parse_document(path.read_bytes()))["mine"]
        self.install(loc.backend, "meld")
        updated = indexed(parse_document(path.read_bytes()))["mine"]
        self.assertEqual(original.getAttribute("custom"), updated.getAttribute("custom"))
        self.assertEqual(original.getElementsByTagName("command")[0].firstChild.data,
                         updated.getElementsByTagName("command")[0].firstChild.data)

    def test_state_directory_must_be_private_even_in_dry_run(self):
        loc = locations("pcmanfm-qt")
        loc.state.mkdir(parents=True, mode=0o755)
        self.install(dry=True, expected=1)
        self.install(expected=1)
        self.assertFalse(loc.target.exists())

    def test_thunar_local_edit_unselected_is_preserved(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld", "vscode-diff")
        data = path.read_bytes().replace(b"<unique-id>fm-action-kit-meld--1</unique-id>",
                                         b"<extra>local edit</extra><unique-id>fm-action-kit-meld--1</unique-id>")
        path.write_bytes(data)
        out, _ = self.invoke("status", "--backend", loc.backend)
        self.assertIn("meld\tmodified", out)
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies", expected=1)
        self.invoke("uninstall", "--backend", loc.backend, "--action", "vscode-diff")
        self.assertIn(b"<extra>local edit</extra>", path.read_bytes())
        self.invoke("uninstall", "--backend", loc.backend, "--all", expected=1)

    def test_thunar_conflict_malformed_and_dtd(self):
        loc, path = self.thunar_fixture()
        for contents in (
            LEGACY.replace(b"<unique-id>mine", b"<unique-id>fm-action-kit-meld--1"),
            b"<actions><action>",
            b"<!DOCTYPE actions [<!ENTITY e 'bad'>]><actions>&e;</actions>",
            (b"<actions><action><unique-id>x</unique-id></action>"
             b"<action><unique-id>x</unique-id></action></actions>"),
        ):
            path.write_bytes(contents)
            self.install("thunar", "meld", expected=1)
            self.assertEqual(path.read_bytes(), contents)
            self.assertFalse(loc.manifest.exists())

    def test_thunar_missing_entry_repaired(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld")
        doc = parse_document(path.read_bytes())
        node = indexed(doc)["fm-action-kit-meld--2"]
        doc.documentElement.removeChild(node)
        path.write_bytes(doc.toxml(encoding="UTF-8"))
        out, _ = self.invoke("status", "--backend", loc.backend)
        self.assertIn("meld\tpartial", out)
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies")
        self.assertIn("fm-action-kit-meld--2", indexed(parse_document(path.read_bytes())))

    def test_pc_forced_update_and_uninstall_preserve_backups(self):
        loc = locations("pcmanfm-qt")
        self.install("pcmanfm-qt", "meld", "vscode-diff")
        file = loc.target / "fm-action-kit-meld.desktop"
        original = file.read_bytes()
        edited = original + b"# local edit\n"
        file.write_bytes(edited)
        manifest = loc.manifest.read_bytes()
        backups = set((loc.state / "backups").iterdir())
        args = ("update", "--backend", loc.backend, "--action", "meld",
                "--allow-missing-dependencies", "--force")
        self.invoke("update", "--backend", loc.backend, "--force", expected=1)
        out, _ = self.invoke(*args, "--dry-run")
        self.assertIn("Force: locally modified managed entry fm-action-kit-meld.desktop", out)
        self.assertEqual(file.read_bytes(), edited)
        self.assertEqual(loc.manifest.read_bytes(), manifest)
        self.assertEqual(set((loc.state / "backups").iterdir()), backups)
        self.invoke(*args)
        self.assertEqual(file.read_bytes(), original)
        backup, = set((loc.state / "backups").iterdir()) - backups
        self.assertEqual((backup / "0.before").read_bytes(), edited)
        out, _ = self.invoke("status", "--backend", loc.backend)
        self.assertIn("meld\tinstalled", out)
        file.write_bytes(edited)
        args = ("uninstall", "--backend", loc.backend, "--action", "meld", "--force")
        self.invoke(*args, "--dry-run")
        self.assertEqual(file.read_bytes(), edited)
        self.invoke(*args)
        self.assertFalse(file.exists())
        self.assertTrue((loc.target / "fm-action-kit-vscode-diff.desktop").exists())

    def test_forced_update_does_not_bypass_dependencies_or_ownership(self):
        self.install()
        loc = locations("pcmanfm-qt")
        file = loc.target / "fm-action-kit-meld.desktop"
        file.write_bytes(b"local edit")
        args = ("update", "--backend", loc.backend, "--action", "meld", "--force")
        with patch("fm_action_kit.management.cli.shutil.which", return_value=None):
            self.invoke(*args, expected=1)
        self.assertEqual(file.read_bytes(), b"local edit")
        self.invoke("update", "--backend", loc.backend, "--action", "vscode-diff",
                    "--allow-missing-dependencies", "--force", expected=1)
        self.invoke("uninstall", "--backend", loc.backend, "--action", "vscode-diff",
                    "--force", expected=1)

    def test_force_refuses_readonly_and_symlinked_managed_files(self):
        loc = locations("pcmanfm-qt")
        self.install()
        file = loc.target / "fm-action-kit-meld.desktop"
        file.write_bytes(b"local edit")
        file.chmod(0o444)
        update = ("update", "--backend", loc.backend, "--action", "meld",
                  "--allow-missing-dependencies", "--force")
        uninstall = ("uninstall", "--backend", loc.backend, "--all", "--force")
        for args in (update, uninstall):
            self.invoke(*args, expected=1)
        self.assertEqual(file.read_bytes(), b"local edit")
        file.unlink()
        outside = self.root / "outside"
        outside.write_text("original")
        file.symlink_to(outside)
        for args in (update, uninstall):
            self.invoke(*args, expected=1)
        self.assertTrue(file.is_symlink())
        self.assertEqual(outside.read_text(), "original")

    def test_thunar_force_resolves_both_profiles_without_touching_others(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld", "open-in-emacs")
        original = path.read_bytes()
        # Both profiles changed, as happens after manual GUI edits.
        edited = original
        for suffix in ("--1", "--2"):
            key = f"fm-action-kit-meld{suffix}".encode()
            edited = edited.replace(b"<unique-id>" + key + b"</unique-id>",
                                    b"<local-edit/>" + b"<unique-id>" + key + b"</unique-id>")
        path.write_bytes(edited)
        self.assertNotEqual(original, edited)
        backups = set((loc.state / "backups").iterdir())
        args = ("update", "--backend", loc.backend, "--action", "meld",
                "--allow-missing-dependencies", "--force")
        out, _ = self.invoke(*args, "--dry-run")
        self.assertIn("Force: locally modified managed entry fm-action-kit-meld--1", out)
        self.assertIn("Force: locally modified managed entry fm-action-kit-meld--2", out)
        self.assertEqual(path.read_bytes(), edited)
        self.invoke(*args)
        self.assertNotIn(b"<local-edit/>", path.read_bytes())
        backup, = set((loc.state / "backups").iterdir()) - backups
        self.assertEqual((backup / "0.before").read_bytes(), edited)
        self.assertEqual(path.read_bytes(), original)
        path.write_bytes(edited)
        self.invoke("uninstall", "--backend", loc.backend, "--action", "meld", "--force")
        self.assertEqual(set(indexed(parse_document(path.read_bytes()))), {
            "mine", "fm-action-kit-open-in-emacs",
        })
        self.assertIn(b"<!-- retained -->", path.read_bytes())
        self.assertEqual(set(load_ownership(loc).actions), {"open-in-emacs"})

    def test_forced_profile_change_never_adopts_unmanaged_native_id(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld")
        data = path.read_bytes().replace(
            b"</actions>",
            b"<action><unique-id>fm-action-kit-meld</unique-id></action></actions>",
        )
        path.write_bytes(data)
        manifest = loc.manifest.read_bytes()
        meld = load_catalog().get("meld")
        result = ThunarBackend().generate([replace(meld, match=meld.match[:1])])
        with self.assertRaisesRegex(ManagementError, "Unmanaged action already exists"):
            plan(loc, load_ownership(loc), result=result, force=True)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(loc.manifest.read_bytes(), manifest)
        path.write_bytes(b"<actions><broken>")
        self.invoke("uninstall", "--backend", loc.backend, "--all", "--force", expected=1)
        self.assertEqual(path.read_bytes(), b"<actions><broken>")

    def test_pc_unmanage_leaves_edited_file_and_prevents_readoption(self):
        loc = locations("pcmanfm-qt")
        self.install()
        file = loc.target / "fm-action-kit-meld.desktop"
        file.write_bytes(b"local edit")
        file.chmod(0o444)
        manifest = loc.manifest.read_bytes()
        backups = set((loc.state / "backups").iterdir())
        args = ("unmanage", "--backend", loc.backend, "--action", "meld")
        out, _ = self.invoke(*args, "--dry-run")
        self.assertIn("Unmanage: meld (keep configuration unchanged)", out)
        self.assertNotIn(str(file), out)
        self.assertEqual(loc.manifest.read_bytes(), manifest)
        self.assertEqual(set((loc.state / "backups").iterdir()), backups)
        self.invoke(*args)
        self.assertEqual(file.read_bytes(), b"local edit")
        self.assertEqual(file.stat().st_mode & 0o777, 0o444)
        backup, = set((loc.state / "backups").iterdir()) - backups
        self.assertEqual((backup / "0.before").read_bytes(), manifest)
        self.assertEqual(load_ownership(loc).actions, {})
        self.install(expected=1)
        self.invoke(*args, expected=1)
        self.invoke("uninstall", "--backend", loc.backend, "--all", "--force")
        self.assertTrue(file.exists())

    def test_thunar_unmanage_preserves_exact_xml_and_other_records(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld", "open-in-emacs")
        data = path.read_bytes().replace(b"<unique-id>fm-action-kit-meld--2</unique-id>",
                                         b"<extra/><unique-id>fm-action-kit-meld--2</unique-id>")
        path.write_bytes(data)
        self.invoke("unmanage", "--backend", loc.backend, "--action", "meld", "--dry-run")
        self.assertEqual(path.read_bytes(), data)
        self.invoke("unmanage", "--backend", loc.backend, "--action", "meld")
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(set(load_ownership(loc).actions), {"open-in-emacs"})
        self.install("thunar", "meld", expected=1)
        self.invoke("update", "--backend", loc.backend, "--allow-missing-dependencies")
        self.assertEqual(path.read_bytes(), data)
        self.invoke("unmanage", "--backend", loc.backend, "--all")
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(load_ownership(loc).actions, {})

    def test_unmanage_can_release_missing_or_unreadable_configuration(self):
        loc, path = self.thunar_fixture()
        self.install("thunar", "meld", "open-in-emacs")
        invalid = b"<broken configuration"
        path.write_bytes(invalid)
        self.invoke("unmanage", "--backend", loc.backend, "--action", "meld")
        self.assertEqual(path.read_bytes(), invalid)
        path.unlink()
        self.invoke("unmanage", "--backend", loc.backend, "--all")
        self.assertFalse(path.exists())
        self.assertEqual(load_ownership(loc).actions, {})

    def test_forced_uninstall_rollback_restores_local_edit(self):
        loc = locations("pcmanfm-qt")
        self.install()
        file = loc.target / "fm-action-kit-meld.desktop"
        file.write_bytes(b"keep this local edit")
        def fail_manifest(path, before, after):
            if path == loc.manifest:
                raise OSError("simulated write failure")
            write_change(path, before, after)

        with patch("fm_action_kit.management.transaction.write_change", side_effect=fail_manifest):
            _, err = self.invoke("uninstall", "--backend", loc.backend, "--all", "--force",
                                 expected=1)
        self.assertIn("rolled back", err)
        self.assertEqual(file.read_bytes(), b"keep this local edit")
        self.assertEqual(set(load_ownership(loc).actions), {"meld"})

    def test_transaction_rolls_back_and_retains_backup(self):
        loc = locations("pcmanfm-qt")
        file = loc.target / "fm-action-kit-meld.desktop"
        original = write_change

        def interrupted(path, before, after):
            if path == loc.manifest:
                raise OSError("simulated write failure")
            original(path, before, after)

        with patch("fm_action_kit.management.transaction.write_change", side_effect=interrupted):
            _, err = self.install(expected=1)
        self.assertIn("rolled back", err)
        self.assertFalse(file.exists())
        self.assertFalse(loc.pending.exists())
        self.assertFalse(loc.manifest.exists())
        self.assertEqual(len(list((loc.state / "backups").iterdir())), 1)

    def test_interrupted_transaction_recovery_and_dry_run(self):
        loc = locations("pcmanfm-qt")
        file = loc.target / "fm-action-kit-meld.desktop"

        def failed(path, before, after):
            if path == loc.manifest:
                raise SystemExit("simulated process exit before manifest")
            write_change(path, before, after)

        with (
            patch("fm_action_kit.management.transaction.write_change", side_effect=failed),
            self.assertRaises(SystemExit),
        ):
            self.install()
        self.assertTrue(file.exists())
        self.assertTrue(loc.pending.exists())
        self.invoke("status", "--backend", loc.backend, expected=1)
        out, _ = self.invoke("recover", "--backend", loc.backend, "--dry-run")
        self.assertIn("Would restore", out)
        self.assertTrue(file.exists())
        data = file.read_bytes()
        file.write_bytes(b"independent edit")
        self.invoke("recover", "--backend", loc.backend, expected=1)
        self.assertTrue(loc.pending.exists())
        file.write_bytes(data)
        self.invoke("recover", "--backend", loc.backend)
        self.assertFalse(file.exists())
        self.assertFalse(loc.pending.exists())

    def test_recovery_preflights_pending_marker_removal(self):
        loc = locations("pcmanfm-qt")
        file = loc.target / "fm-action-kit-meld.desktop"

        def interrupted(path, before, after):
            if path == loc.manifest:
                raise SystemExit("simulated interruption")
            write_change(path, before, after)

        with (
            patch("fm_action_kit.management.transaction.write_change", side_effect=interrupted),
            self.assertRaises(SystemExit),
        ):
            self.install()
        loc.pending.chmod(0o444)
        original = file.read_bytes()
        for options in (("--dry-run",), ()):
            _, err = self.invoke("recover", "--backend", loc.backend, *options, expected=1)
            self.assertIn("Read-only configuration file", err)
            self.assertEqual(file.read_bytes(), original)
            self.assertTrue(loc.pending.exists())
        loc.pending.chmod(0o600)
        self.invoke("recover", "--backend", loc.backend)
        self.assertFalse(file.exists())
        self.assertFalse(loc.pending.exists())

    def test_corrupt_or_unsafe_manifest_fails_closed(self):
        loc = locations("pcmanfm-qt")
        self.install()
        manifest = json.loads(loc.manifest.read_text())
        manifest["actions"]["meld"] = {"../victim": "a" * 64}
        loc.manifest.write_text(json.dumps(manifest))
        self.invoke("uninstall", "--backend", loc.backend, "--all", expected=1)
        self.assertTrue((loc.target / "fm-action-kit-meld.desktop").exists())

    def test_write_change_compare_and_no_overwrite(self):
        path = self.root / "file"
        path.write_bytes(b"external")
        with self.assertRaises(ManagementError):
            write_change(path, None, Snapshot(b"unsafe", 0o600))
        self.assertEqual(read_snapshot(path).data, b"external")


if __name__ == "__main__":
    unittest.main()
