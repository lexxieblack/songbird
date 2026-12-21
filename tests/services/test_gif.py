import asyncio
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest

from songbird.config import GifSettings, Settings
from songbird.models.exception import GifError
from songbird.services import gif as gif_module
from songbird.services.gif import GifService


@pytest.fixture
def service(settings: Settings) -> GifService:
    return GifService(settings.gif)


def _fake_ytdlp(monkeypatch: pytest.MonkeyPatch, error: Exception | None = None) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    class FakeYDL:
        def __init__(self, params: dict[str, Any]) -> None:
            captured["params"] = params

        def __enter__(self) -> "FakeYDL":
            return self

        def __exit__(self, *_exc: object) -> Literal[False]:
            return False

        def extract_info(self, url: str, download: bool = True) -> dict[str, str]:  # noqa: ARG002
            captured["url"] = url
            if error is not None:
                raise error
            Path(captured["params"]["outtmpl"].replace("%(ext)s", "mp4")).write_bytes(b"video")
            return {"id": "1"}

    monkeypatch.setattr(
        gif_module,
        "yt_dlp",
        SimpleNamespace(YoutubeDL=FakeYDL),
    )
    monkeypatch.setattr(gif_module, "DownloadError", RuntimeError)
    return captured


async def test_from_link_rejects_an_unsupported_domain(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: "example.com")

    with pytest.raises(GifError, match="supported sites"):
        await service.from_link("https://example.com/video", 0, 5, 10_000)


async def test_from_link_rejects_a_non_http_link(service: GifService) -> None:
    with pytest.raises(GifError, match="valid http"):
        await service.from_link("not a link", 0, 5, 10_000)


@pytest.mark.parametrize("domain", ["discordapp.com", "discordapp.net"])
async def test_from_link_accepts_discord_media_domains(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
    domain: str,
) -> None:
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: domain)
    captured = _fake_ytdlp(monkeypatch)

    async def fake_convert(*_args: object, **_kwargs: object) -> bytes:
        return b"GIF89a"

    monkeypatch.setattr(service, "_convert", fake_convert)
    url = f"https://cdn.{domain}/attachments/1/2/clip.mp4?ex=1&is=2&hm=3&"

    assert await service.from_link(url, 0, 5, 10_000) == b"GIF89a"
    assert captured["url"] == url


class _FakeProcess:
    def __init__(self, *, returncode: int | None = 0, stderr: bytes = b"", hangs: bool = False) -> None:
        self.returncode = returncode
        self._stderr = stderr
        self._hangs = hangs
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._hangs:
            await asyncio.sleep(3600)
        return b"", self._stderr

    async def wait(self) -> int:
        return self.returncode or 0

    def kill(self) -> None:
        self.killed = True


async def test_ffmpeg_timeout_raises_gif_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    process = _FakeProcess(returncode=None, hangs=True)

    async def fake_exec(*_args: object, **_kwargs: object) -> _FakeProcess:
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    service = GifService(GifSettings(ffmpeg_timeout_seconds=1))

    with pytest.raises(GifError, match="took too long"):
        await service._run_ffmpeg(tmp_path / "in", tmp_path / "out", 0, 1, 480, 15)

    assert process.killed is True


@pytest.mark.parametrize(("still", "kind"), [(False, "video"), (True, "image")])
async def test_ffmpeg_failure_raises_gif_error(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    still: bool,
    kind: str,
) -> None:
    async def fake_exec(*_args: object, **_kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=1, stderr=b"bad input")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    with pytest.raises(GifError, match=f"couldn't convert that {kind}"):
        await service._run_ffmpeg(tmp_path / "in", tmp_path / "out", 0, 1, 480, 15, still=still)


async def test_from_link_asks_ytdlp_for_only_the_window(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: "x.com")
    captured = _fake_ytdlp(monkeypatch)
    calls: list[tuple[int, int]] = []

    async def fake_convert(source: Path, tmp: Path, *, seek: int, duration: int, max_bytes: int) -> bytes:  # noqa: ARG001
        calls.append((seek, duration))
        return b"GIF89a"

    monkeypatch.setattr(service, "_convert", fake_convert)

    assert await service.from_link("https://x.com/user/status/1", 3, 7, 10_000) == b"GIF89a"

    params = captured["params"]
    assert params["download_ranges"]({}, None) == [{"start_time": 3, "end_time": 10}]
    assert params["format"] == "bv*[ext=mp4]/bv*/b[ext=mp4]/b"
    assert params["ffmpeg_location"] == service.ffmpeg_path
    assert params["max_filesize"] == service.settings.max_source_bytes
    assert "cookiefile" not in params
    assert calls == [(0, 7)]


async def test_from_link_passes_the_cookie_file_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = GifService(GifSettings(cookies_file="cookies.txt"))
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: "instagram.com")
    captured = _fake_ytdlp(monkeypatch)

    async def fake_convert(*_args: object, **_kwargs: object) -> bytes:
        return b"GIF89a"

    monkeypatch.setattr(service, "_convert", fake_convert)
    await service.from_link("https://instagram.com/p/1", 0, 5, 10_000)

    assert captured["params"]["cookiefile"] == "cookies.txt"


async def test_from_link_maps_a_download_error(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: "tiktok.com")
    _fake_ytdlp(monkeypatch, error=RuntimeError("max-filesize"))

    with pytest.raises(GifError, match="larger than the limit"):
        await service.from_link("https://tiktok.com/@a/video/1", 0, 5, 10_000)


async def test_from_link_maps_a_generic_download_error(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gif_module, "domain_of", lambda _url: "tiktok.com")
    _fake_ytdlp(monkeypatch, error=RuntimeError("HTTP Error 404"))

    with pytest.raises(GifError, match="couldn't fetch"):
        await service.from_link("https://tiktok.com/@a/video/1", 0, 5, 10_000)


async def test_from_bytes_rejects_empty_and_oversized_input(service: GifService) -> None:
    with pytest.raises(GifError, match="empty"):
        await service.from_bytes(b"", 0, 5, 10_000)

    with pytest.raises(GifError, match="larger than the limit"):
        await service.from_bytes(b"x" * (service.settings.max_source_bytes + 1), 0, 5, 10_000)


def test_ladder_shrinks_side_and_fps(service: GifService) -> None:
    assert service._ladder() == [(480, 15), (360, 12), (240, 8)]


def test_bundled_ffmpeg_is_exposed_on_path_as_ffmpeg(service: GifService) -> None:
    found = shutil.which("ffmpeg")

    assert found is not None
    assert Path(found).resolve() == Path(service.ffmpeg_path).resolve()


async def test_from_image_rejects_empty_and_oversized_input(service: GifService) -> None:
    with pytest.raises(GifError, match="empty"):
        await service.from_image(b"", 10_000)

    with pytest.raises(GifError, match="larger than the limit"):
        await service.from_image(b"x" * (service.settings.max_source_bytes + 1), 10_000)


async def test_from_image_encodes_a_single_still(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, int, bool]] = []

    async def fake_convert(
        _source: Path,
        _tmp: Path,
        *,
        seek: int,
        duration: int,
        max_bytes: int,  # noqa: ARG001
        still: bool = False,
    ) -> bytes:
        calls.append((seek, duration, still))
        return b"GIF89a"

    monkeypatch.setattr(service, "_convert", fake_convert)

    assert await service.from_image(b"png", 10_000) == b"GIF89a"
    assert calls == [(0, 1, True)]


async def test_convert_walks_down_until_the_gif_fits(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sizes = [30_000, 20_000, 5_000]
    rungs: list[tuple[int, int]] = []

    async def fake_ffmpeg(
        _source: Path,
        output: Path,
        *,
        seek: int,  # noqa: ARG001
        duration: int,  # noqa: ARG001
        side: int,
        fps: int,
        still: bool = False,  # noqa: ARG001
    ) -> None:
        rungs.append((side, fps))
        output.write_bytes(b"g" * sizes[len(rungs) - 1])

    monkeypatch.setattr(service, "_run_ffmpeg", fake_ffmpeg)
    source = tmp_path / "source"
    source.write_bytes(b"video")

    assert await service._convert(source, tmp_path, seek=0, duration=5, max_bytes=10_000) == b"g" * 5_000
    assert rungs == [(480, 15), (360, 12), (240, 8)]


async def test_convert_fails_when_every_rung_is_too_big(
    service: GifService,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def fake_ffmpeg(source: Path, output: Path, **_kwargs: object) -> None:  # noqa: ARG001
        output.write_bytes(b"g" * 50_000)

    monkeypatch.setattr(service, "_run_ffmpeg", fake_ffmpeg)
    source = tmp_path / "source"
    source.write_bytes(b"video")

    with pytest.raises(GifError, match="won't fit"):
        await service._convert(source, tmp_path, seek=0, duration=5, max_bytes=10_000)


async def test_real_ffmpeg_encodes_a_gif(service: GifService, tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            service.ffmpeg_path,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=32x32:rate=10:duration=2",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
    )

    data = await service.from_bytes(source.read_bytes(), 1, 1, 5_000_000)

    assert data.startswith(b"GIF8")


async def test_real_ffmpeg_encodes_an_image_as_a_single_frame_gif(service: GifService, tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    subprocess.run(
        [
            service.ffmpeg_path,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:size=32x48:rate=1:duration=1",
            "-frames:v",
            "1",
            str(source),
        ],
        check=True,
    )

    data = await service.from_image(source.read_bytes(), 5_000_000)

    assert data.startswith(b"GIF8")
    width = int.from_bytes(data[6:8], "little")
    height = int.from_bytes(data[8:10], "little")
    raw = subprocess.run(
        [
            service.ffmpeg_path,
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        input=data,
        capture_output=True,
        check=True,
    ).stdout
    assert len(raw) == width * height * 3
