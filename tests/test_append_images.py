"""Real ImageMagick composition and defensive publication tests."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_catalog
from fm_action_kit.model import Kind, RefArgument, Reference
from fm_action_kit.runtime import HelperDefinitionError, compile_helper, execution_dependencies
from fm_action_kit.runtime.append_images import AppendImagesError, append_images

_RED = bytes((255, 0, 0, 255))
_BLUE = bytes((0, 0, 255, 255))
_GREEN = bytes((0, 128, 0, 255))
_CLEAR = bytes((0, 0, 0, 0))
_WHITE = bytes((255, 255, 255, 255))


class RegistryTests(unittest.TestCase):
    def test_exact_helper_signature(self):
        action = load_catalog().get("append-images-horizontal")
        self.assertEqual(execution_dependencies(action), ("fm-action-kit", "magick"))
        self.assertEqual(compile_helper(action).args, (
            "run-helper", "append-images", "--direction", "horizontal",
            "--order", "natural", "--", RefArgument(Reference.SELECTION_PATHS),
        ))
        invalid = replace(action, run=replace(action.run, args=(
            "diagonal", RefArgument(Reference.SELECTION_PATHS),
        )))
        wrong_kind = replace(action, match=(replace(action.match[0], kind=Kind.ANY),))
        for item in (invalid, wrong_kind):
            with self.subTest(item=item):
                with self.assertRaises(HelperDefinitionError):
                    compile_helper(item)
                self.assertEqual(PcmanfmQtBackend().generate([item]).artifacts, ())
                self.assertEqual(ThunarBackend().generate([item]).artifacts, ())

    def test_circular_parent_is_a_clean_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            loop = root / "loop"
            loop.symlink_to(loop, target_is_directory=True)
            for paths, output in (
                ([loop / "a.png", loop / "b.png"], None),
                ([root / "a.png", root / "b.png"], loop / "output.png"),
            ):
                with self.subTest(output=output):
                    with self.assertRaisesRegex(AppendImagesError, "Cannot resolve directory"):
                        append_images(paths, output=output)
                    args = ["run-helper", "append-images"]
                    if output:
                        args.extend(("--output", str(output)))
                    err = io.StringIO()
                    with redirect_stderr(err):
                        self.assertEqual(main([*args, "--", *map(str, paths)]), 1)
                    self.assertIn("Cannot resolve directory", err.getvalue())
            self.assertEqual(list(root.iterdir()), [loop])

    def test_minimum_count_and_invalid_background(self):
        for paths in ([], ["one.png"], ["one.png"] * 129):
            with self.assertRaisesRegex(AppendImagesError, "Select between"):
                append_images(paths)
        with self.assertRaisesRegex(AppendImagesError, "Background"):
            append_images(["one", "two"], background="@/etc/passwd")


class ImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("magick"):
            if os.environ.get("FM_ACTION_KIT_TEST_MAGICK"):
                raise AssertionError("ImageMagick 7 is required in CI")
            raise unittest.SkipTest("ImageMagick 7 not available")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # The suite passes special characters through Python's file APIs,
        # never through ImageMagick's filename grammar.
        self.first = self.image("image10 ' [1] %d.png", "3x1", "red")
        self.second = self.image("image2 \n.png", "1x2", "blue")

    def image(self, name, size, color):
        path = self.root / name
        blob = subprocess.check_output(["magick", "-size", size, f"xc:{color}", "PNG:-"])
        path.write_bytes(blob)
        return path

    def pixels(self, path):
        # Pass bytes instead of a filename to the independent result oracle.
        contents = path.read_bytes()
        result = subprocess.check_output(
            ["magick", "PNG:-", "-alpha", "on", "-depth", "8", "RGBA:-"],
            input=contents,
        )
        return [result[i:i + 4] for i in range(0, len(result), 4)]

    def dimensions(self, path):
        return subprocess.check_output(
            ["magick", "identify", "-format", "%wx%h", "-"], input=path.read_bytes(),
        ).decode()

    def assert_no_stage(self):
        self.assertEqual(list(self.root.glob(".fm-action-kit-append-*")), [])

    def test_vertical_input_order_and_transparent_padding(self):
        result = append_images([self.first, self.second])
        self.assertRegex(result.name, r"^joined-vertical\.\d{4}-\d\d-\d\d\.\d\d:\d\d:\d\d\.png$")
        self.assertEqual(self.dimensions(result), "3x3")
        self.assertEqual(self.pixels(result), [_RED] * 3 + [_BLUE, _CLEAR, _CLEAR] * 2)
        self.assert_no_stage()

    def test_horizontal_natural_order_and_center_alignment(self):
        third = self.image("image1.png", "2x1", "green")
        result = append_images([self.first, self.second, third], order="natural",
                               direction="horizontal", align="end", background="white")
        self.assertEqual(self.dimensions(result), "6x2")
        self.assertEqual(self.pixels(result), [
            _WHITE, _WHITE, _BLUE, _WHITE, _WHITE, _WHITE,
            _GREEN, _GREEN, _BLUE, _RED, _RED, _RED,
        ])
        centered = append_images([self.first, self.second], align="center")
        self.assertEqual(self.pixels(centered), [_RED] * 3 + [_CLEAR, _BLUE, _CLEAR] * 2)

    def test_natural_order_and_timestamp_collisions(self):
        now = datetime(2026, 12, 18, 12, 30, 45, tzinfo=UTC)
        with patch("fm_action_kit.runtime.append_images.datetime") as clock:
            clock.now.return_value = now
            first = append_images([self.first, self.second], order="natural")
            second = append_images([self.first, self.second], order="natural")
        self.assertEqual(second.name, first.stem + "-2.png")
        self.assertEqual(self.pixels(first), [_BLUE, _CLEAR, _CLEAR] * 2 + [_RED] * 3)
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_explicit_output_different_parents_and_special_names(self):
        nested = self.root / "sub [a] %d"
        nested.mkdir()
        moved = nested / self.second.name
        self.second.rename(moved)
        with self.assertRaisesRegex(AppendImagesError, "different directories"):
            append_images([self.first, moved])
        output = self.root / "out %[scene] [0] ; @ ' .PNG"
        self.assertEqual(append_images([self.first, moved], output=output), output)
        original = output.read_bytes()
        with self.assertRaises(FileExistsError):
            append_images([self.first, moved], output=output)
        self.assertEqual(output.read_bytes(), original)
        self.assert_no_stage()

    def test_dangling_and_racing_destinations_are_never_replaced(self):
        occupied = self.root / "dangling.png"
        occupied.symlink_to("missing")
        with self.assertRaises(FileExistsError):
            append_images([self.first, self.second], output=occupied)
        self.assertTrue(occupied.is_symlink())
        dest = self.root / "race.png"
        original_link = os.link

        def race(source, target, **kwargs):
            Path(target).write_bytes(b"competitor")
            return original_link(source, target, **kwargs)

        with (
            patch("fm_action_kit.runtime.append_images.os.link", side_effect=race),
            self.assertRaises(FileExistsError),
        ):
            append_images([self.first, self.second], output=dest)
        self.assertEqual(dest.read_bytes(), b"competitor")
        self.assert_no_stage()

    def test_static_format_allowlist_and_animated_rejection(self):
        text = self.root / "fake.png"
        text.write_text("not an image")
        gif = self.root / "animation.gif"
        gif.write_bytes(subprocess.check_output([
            "magick", "-size", "2x2", "xc:red", "-size", "2x2", "xc:blue", "GIF:-",
        ]))
        apng = self.root / "animation.png"
        apng.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\x08acTL" + b"\0" * 12)
        output = self.root / "output.png"
        for bad in (text, gif, apng, self.root):
            with self.subTest(bad=bad):
                with self.assertRaises(AppendImagesError):
                    append_images([self.first, bad], output=output)
                self.assertFalse(output.exists())
                self.assert_no_stage()

    def test_static_raster_formats_and_multipage_tiff(self):
        for coder in ("JPEG", "GIF", "WEBP", "BMP", "TIFF"):
            with self.subTest(coder=coder):
                source = self.root / f"image.{coder.lower()}"
                source.write_bytes(subprocess.check_output([
                    "magick", "-size", "2x1", "xc:red", f"{coder}:-",
                ]))
                result = append_images([source, self.second])
                self.assertEqual(self.dimensions(result), "2x3")
        multi = self.root / "multi.tiff"
        multi.write_bytes(subprocess.check_output([
            "magick", "-size", "2x1", "xc:red", "-size", "2x1", "xc:blue", "TIFF:-",
        ]))
        with self.assertRaisesRegex(AppendImagesError, "multi-page"):
            append_images([self.first, multi])
        self.assert_no_stage()

    def test_accept_symlink_to_regular_image_reject_fifo(self):
        link = self.root / "link.png"
        link.symlink_to(self.first)
        result = append_images([link, self.second])
        self.assertEqual(self.dimensions(result), "3x3")
        fifo = self.root / "fifo.png"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(AppendImagesError, "Not a regular"):
            append_images([self.first, fifo])
        self.assert_no_stage()

    def test_jpeg_and_lossless_webp_output(self):
        jpeg = self.root / "output.jpg"
        with self.assertRaisesRegex(AppendImagesError, "opaque"):
            append_images([self.first, self.second], output=jpeg)
        append_images([self.first, self.second], output=jpeg, background="white")
        self.assertTrue(jpeg.read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertEqual(self.dimensions(jpeg), "3x3")
        webp = self.root / "output.webp"
        append_images([self.first, self.second], output=webp)
        self.assertEqual(webp.read_bytes()[8:12], b"WEBP")
        self.assertEqual(self.dimensions(webp), "3x3")

    def test_error_has_no_publication_and_cli_prints_destination(self):
        broken = self.root / "broken.png"
        broken.write_bytes(b"\x89PNG\r\n\x1a\n")
        output = self.root / "final.png"
        err, out = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            self.assertEqual(main(["run-helper", "append-images", "--output", str(output),
                                   "--", str(self.first), str(broken)]), 1)
            self.assertFalse(output.exists())
            self.assertEqual(out.getvalue(), "")
            self.assertIn("ImageMagick failed", err.getvalue())
            self.assertEqual(main(["run-helper", "append-images", "--output", str(output),
                                   "--", str(self.first), str(self.second)]), 0)
        self.assertEqual(out.getvalue().strip(), str(output))
        self.assert_no_stage()

    def test_resource_limit_and_missing_executable(self):
        with (
            patch("fm_action_kit.runtime.append_images._MAX_INPUT_BYTES", 16),
            self.assertRaisesRegex(AppendImagesError, "512 MiB"),
        ):
            append_images([self.first, self.second])
        with (
            patch("fm_action_kit.runtime.append_images._MAX_PIXELS", 1),
            self.assertRaisesRegex(AppendImagesError, "megapixel"),
        ):
            append_images([self.first, self.second])
        with (
            patch("fm_action_kit.runtime.append_images.IMAGE_CLIENT", "no-such-fmak-magick"),
            self.assertRaisesRegex(AppendImagesError, "Required executable unavailable"),
        ):
            append_images([self.first, self.second])
        self.assert_no_stage()


if __name__ == "__main__":
    unittest.main()
