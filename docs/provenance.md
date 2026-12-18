# Catalog provenance

The initial action definitions were written for this project based on user
requirements and the supplied PCManFM-Qt action collection, the Thunar
`uca.xml` example and the behavior of the supplied auxiliary scripts.

- Meld retains comparison of two or three files or two or three directories.
- VS Code remains a two-file diff.
- Emacs originally opened a directory, including its background. Phase 2.2.1
  generalizes it to local file and directory selections and adds Emacs Client.
- Five terminal launchers use structured arguments rather than the original
  common shell wrapper.
- Disk Usage launches Filelight and uses a corresponding icon.
- Duplicate is implemented independently in Python in Phase 3.1, retaining
  numbered naming as an option, defaulting to local timestamps, and preserving
  link-object behavior. Follow Symbolic Links is implemented independently
  in Phase 3.2, retaining the intention of revealing final targets while
  using typed D-Bus arguments and properly encoded URIs.

- Phase 3.3 retains the original image-joining action’s intent but uses
  ImageMagick 7 through an independently implemented, validated helper.

The original scripts and legacy desktop entry source files are not
redistributed. References supplied in comments include the PCManFM-Qt
custom-actions collection (https://github.com/stefonarch/custom-actions/)
and a Unix Stack Exchange answer (https://unix.stackexchange.com/a/665076).
Any future incorporation of third-party source must first establish its
license, required attribution and compatibility with the project's license.
The draft MIT license uses the collective project contributors as copyright
holder; confirm ownership and attribution before publishing externally.

Desktop wallpaper, the default terminal launcher, and
privileged actions are not yet included in the initial catalog. Phase 2.2.1
generates ten direct-command actions for PCManFM-Qt; Phase 3.1 adds the
Duplicate runtime while keeping the unrestricted bundled definition skipped
for that backend.
