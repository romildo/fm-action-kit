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
- Duplicate and Follow Symbolic Links are declarative, planned helper calls,
  not implementations of the supplied shell scripts.

The original scripts and legacy desktop entry source files are not
redistributed. References supplied in comments include the PCManFM-Qt
custom-actions collection (https://github.com/stefonarch/custom-actions/)
and a Unix Stack Exchange answer (https://unix.stackexchange.com/a/665076).
Any future incorporation of third-party source must first establish its
license, required attribution and compatibility with the project's license.
The draft MIT license uses the collective project contributors as copyright
holder; confirm ownership and attribution before publishing externally.

Image append, desktop wallpaper, the default terminal launcher, and
privileged actions are not yet included in the initial catalog. Phase 2.2.1
generates ten direct-command actions for PCManFM-Qt; the two planned
helpers still have no runtime implementation.
