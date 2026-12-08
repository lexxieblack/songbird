"""Turn short videos or still images into GIFs with the ffmpeg binary bundled by imageio-ffmpeg."""

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from structlog import BoundLogger
from yt_dlp.utils import DownloadCancelled, DownloadError

from songbird.config import GifSettings
from songbird.models.exception import GifError
from songbird.utils.logging import get_logger
from songbird.utils.urls import domain_of

_FILTER = "fps={fps},scale='min({side},iw)':'min({side},ih)':force_original_aspect_ratio=decrease,split[a][b];[a]palettegen[p];[b][p]paletteuse"
_PARTIAL_SUFFIXES = {".part", ".ytdl", ".temp"}


def _bundled_ffmpeg() -> str:
    """Put the bundled binary on PATH, named `ffmpeg`.

    yt-dlp's partial downloader checks for `ffmpeg` on PATH even when
    `ffmpeg_location` is set (upstream TODO), so a symlink is the only way to
    make section downloads work without a system install.
    """
    binary = Path(imageio_ffmpeg.get_ffmpeg_exe())
    bin_dir = Path(tempfile.gettempdir()) / "songbird-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    link = bin_dir / "ffmpeg"
    if link.resolve() != binary.resolve():
        link.unlink(missing_ok=True)
        link.symlink_to(binary)

    path = os.environ.get("PATH", "")
    if str(bin_dir) not in path.split(os.pathsep):
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{path}"
    return str(binary)


class GifService:
    def __init__(
        self,
        settings: GifSettings,
        logger: BoundLogger | None = None,
    ) -> None:
        self.settings = settings
        self.logger = logger or get_logger(__name__)
        self.ffmpeg_path = _bundled_ffmpeg()
        # One job at a time: GIF encoding pegs a core, and the Pi has four.
        # shortcut: serial conversions; widen to a small pool if throughput matters.
        self._semaphore = asyncio.Semaphore(1)

    async def from_link(self, url: str, start: int, duration: int, max_bytes: int) -> bytes:
        self._check_link(url)
        async with self._semaphore:
            with tempfile.TemporaryDirectory(prefix="songbird-gif-") as tmp:
                source = await asyncio.to_thread(self._download, url, Path(tmp), start, duration)
                # yt-dlp cuts the requested window itself, so ffmpeg starts at zero.
                return await self._convert(source, Path(tmp), seek=0, duration=duration, max_bytes=max_bytes)

    async def from_bytes(self, data: bytes, start: int, duration: int, max_bytes: int) -> bytes:
        if not data:
            raise GifError("That attachment was empty.")
        if len(data) > self.settings.max_source_bytes:
            raise GifError("That video is larger than the limit.")

        async with self._semaphore:
            with tempfile.TemporaryDirectory(prefix="songbird-gif-") as tmp:
                source = Path(tmp) / "source"
                source.write_bytes(data)
                return await self._convert(source, Path(tmp), seek=start, duration=duration, max_bytes=max_bytes)

    async def from_image(self, data: bytes, max_bytes: int) -> bytes:
        """Encode a still image as a one-frame GIF, which Discord's GIF picker accepts."""
        if not data:
            raise GifError("That attachment was empty.")
        if len(data) > self.settings.max_source_bytes:
            raise GifError("That image is larger than the limit.")

        async with self._semaphore:
            with tempfile.TemporaryDirectory(prefix="songbird-gif-") as tmp:
                source = Path(tmp) / "source"
                source.write_bytes(data)
                return await self._convert(source, Path(tmp), seek=0, duration=1, max_bytes=max_bytes, still=True)

    def _check_link(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise GifError("Please provide a valid http(s) link.")
        if domain_of(url) not in self.settings.sources:
            raise GifError("I can only turn videos from my supported sites into GIFs.")

    def _download(self, url: str, tmp: Path, start: int, duration: int) -> Path:
        """Runs in a worker thread: yt-dlp is synchronous."""

        def section(_info: dict[str, Any], _ydl: Any) -> list[dict[str, Any]]:
            # shortcut: cuts land on keyframes, so `start` can be a second or two early.
            # Re-encode the cut (force_keyframes_at_cuts) if frame-exact starts matter.
            return [{"start_time": start, "end_time": start + duration}]

        def limit(status: dict[str, Any]) -> None:
            if status.get("status") == "downloading" and status.get("downloaded_bytes", 0) > self.settings.max_source_bytes:
                raise DownloadCancelled("source too large")

        params: dict[str, Any] = {
            "outtmpl": str(tmp / "source.%(ext)s"),
            "format": "bv*[ext=mp4]/bv*/b[ext=mp4]/b",
            "noplaylist": True,
            "playlist_items": "1",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "socket_timeout": 20,
            "retries": 1,
            "max_filesize": self.settings.max_source_bytes,
            "download_ranges": section,
            "progress_hooks": [limit],
            "ffmpeg_location": self.ffmpeg_path,
            "restrictfilenames": True,
        }
        if self.settings.cookies_file:
            params["cookiefile"] = self.settings.cookies_file

        try:
            # yt-dlp types `params` as a private TypedDict; the documented API takes a plain dict.
            with yt_dlp.YoutubeDL(cast(Any, params)) as ydl:
                ydl.extract_info(url, download=True)
        except DownloadCancelled as e:
            raise GifError("That video is larger than the limit.") from e
        except DownloadError as e:
            if "max-filesize" in str(e):
                raise GifError("That video is larger than the limit.") from e
            raise GifError("I couldn't fetch that video.") from e

        files = [path for path in tmp.iterdir() if path.is_file() and path.suffix not in _PARTIAL_SUFFIXES]
        if not files:
            raise GifError("I couldn't find a video in that post.")
        return max(files, key=lambda path: path.stat().st_size)

    async def _convert(self, source: Path, tmp: Path, seek: int, duration: int, max_bytes: int, *, still: bool = False) -> bytes:
        max_bytes = min(max_bytes, self.settings.max_output_bytes)
        for index, (side, fps) in enumerate(self._ladder()):
            output = tmp / f"out-{index}.gif"
            await self._run_ffmpeg(source, output, seek=seek, duration=duration, side=side, fps=fps, still=still)
            data = output.read_bytes()
            self.logger.debug("GIF rung encoded", side=side, fps=fps, bytes=len(data))
            if len(data) <= max_bytes:
                return data

        limit_mb = max_bytes // (1024 * 1024)
        if still:
            raise GifError(f"That image won't fit as a GIF under {limit_mb} MB. Try a smaller one.")
        raise GifError(f"That clip won't fit as a GIF under {limit_mb} MB. Try a shorter one.")

    def _ladder(self) -> list[tuple[int, int]]:
        side, fps = self.settings.max_side, self.settings.fps
        # shortcut: three fixed rungs, floor at side // 2; add rungs below that if noisy footage still overshoots.
        return [
            (side, fps),
            (int(side * 0.75), max(8, int(fps * 0.8))),
            (side // 2, max(8, fps // 2)),
        ]

    async def _run_ffmpeg(
        self, source: Path, output: Path, seek: int, duration: int, side: int, fps: int, *, still: bool = False
    ) -> None:
        args = [self.ffmpeg_path, "-nostdin", "-y", "-v", "error"]
        if seek:
            args += ["-ss", str(seek)]
        args += ["-i", str(source)]
        args += ["-frames:v", "1"] if still else ["-t", str(duration)]
        args += [
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            _FILTER.format(side=side, fps=fps),
            "-loop",
            "0",
            str(output),
        ]

        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), timeout=self.settings.ffmpeg_timeout_seconds)
        except TimeoutError as e:
            process.kill()
            await process.wait()
            raise GifError("That clip took too long to convert.") from e

        if process.returncode != 0:
            self.logger.warning("ffmpeg failed", code=process.returncode, stderr=stderr.decode(errors="replace")[-500:])
            raise GifError("I couldn't convert that image." if still else "I couldn't convert that video.")
