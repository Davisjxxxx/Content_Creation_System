"""Create media privately and publish complete files atomically without replacing a name."""
from __future__ import annotations

from dataclasses import dataclass
import os
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Callable


def private_output_directory(parent: Path) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".avatar-output-", dir=parent))


def publish_output(target: Path, produce: Callable[[Path], None], *, rename_on_collision: bool = True) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".avatar-output-", dir=target.parent) as reserved:
        staged = Path(reserved) / target.name
        produce(staged)
        if staged.is_symlink() or not staged.is_file() or staged.stat().st_size == 0:
            raise OSError(f"Output producer did not create a regular nonempty file: {target.name}")
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        candidate = target
        while True:
            try:
                os.link(staged, candidate, follow_symlinks=False)
                directory = os.open(candidate.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                return candidate
            except FileExistsError:
                if not rename_on_collision:
                    raise
                candidate = target.with_name(f"{target.stem}_{uuid.uuid4().hex}{target.suffix}")


def publish_text(target: Path, text: str) -> Path:
    return publish_output(target, lambda staged: staged.write_text(text, encoding="utf-8"))


@dataclass(frozen=True)
class PublishedOutput(os.PathLike[str]):
    """A live acquisition. Its descriptors are borrowed only during registry admission."""

    path: Path
    fd: int
    parent_fd: int
    identity: tuple[int, int, int, int]

    def __fspath__(self) -> str:
        return str(self.path)


def file_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns


def publish_managed_output(target: Path, produce: Callable[[int], None],
                           admit: Callable[[PublishedOutput], None]) -> Path:
    """Create, produce and publish the application's own inode before offering it to the registry."""
    target.parent.mkdir(parents=True, exist_ok=True)
    parent = target.parent.resolve(strict=True)
    parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Anchor both the private directory and the no-replace publication to the open parent.
        with tempfile.TemporaryDirectory(prefix=".avatar-output-", dir=f"/proc/self/fd/{parent_fd}") as private:
            with os.fdopen(os.open(Path(private) / "asset", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600),
                           "r+b", buffering=0) as stream:
                fd = stream.fileno()
                produce(fd)
                os.fsync(fd)
                original = os.fstat(fd)
                if not stat.S_ISREG(original.st_mode) or original.st_nlink != 1 or original.st_size <= 0:
                    raise OSError("Managed output is not an exclusive nonempty file")
                candidate = target.name
                while True:
                    try:
                        # linkat follows the procfs descriptor reference and cannot adopt a replaced staging name.
                        os.link(f"/proc/self/fd/{fd}", candidate, dst_dir_fd=parent_fd, follow_symlinks=True)
                        break
                    except FileExistsError:
                        candidate = f"{target.stem}_{uuid.uuid4().hex}{target.suffix}"
                staged = Path(private) / "asset"
                if not os.path.samestat(staged.lstat(), original):
                    raise OSError("Managed staging identity changed during publication")
                staged.unlink()
                os.fsync(parent_fd)
                published = os.fstat(fd)
                if published.st_nlink != 1 or not os.path.samestat(published, original):
                    raise OSError("Managed ownership could not be established after publication")
                path = parent / candidate
                admit(PublishedOutput(path, fd, parent_fd, file_identity(published)))
                return path
    finally:
        os.close(parent_fd)


def render_output(command: list[str], target: Path, *, timeout: int = 600,
                  admit: Callable[[PublishedOutput], None] | None = None) -> Path:
    """The subprocess receives a private output name or the exclusively created descriptor."""
    if admit is not None:
        suffix = target.suffix.lower()
        container, encoding = {
            ".png": ("image2pipe", ["-c:v", "png"]),
            ".mp4": ("mp4", []), ".m4v": ("mp4", []), ".mov": ("mov", []),
            ".webm": ("webm", []), ".mkv": ("matroska", []), ".avi": ("avi", []),
        }[suffix]

        def render_managed(fd: int) -> None:
            subprocess.run([command[0], "-nostdin", "-y", *command[1:], *encoding, "-f", container,
                            f"/proc/self/fd/{fd}"], pass_fds=(fd,), check=True, capture_output=True, timeout=timeout)
            from .media_validation import validate_media
            validate_media(Path(f"/proc/{os.getpid()}/fd/{fd}"), suffix=suffix)

        return publish_managed_output(target, render_managed, admit)

    def render(staged: Path) -> None:
        subprocess.run([command[0], "-nostdin", "-n", *command[1:], str(staged)],
                       check=True, capture_output=True, timeout=timeout)
        from .media_validation import validate_media
        validate_media(staged)
    return publish_output(target, render)
