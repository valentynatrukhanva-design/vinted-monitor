import pytest

from vinted_monitor import updater
from vinted_monitor.updater import Release, UpdateError, cleanup, download, newer, swap
from fakes import FakeResponse, FakeSession


def feed(tag="monitor-v48", name="VintedMonitor.exe", status=200):
    return FakeSession({"api.github.com": FakeResponse(status, {
        "tag_name": tag, "assets": [{"name": name, "browser_download_url": "https://x/VintedMonitor.exe", "size": 7}]})})


def test_newer_release_is_offered():
    rel = newer(feed(), build=47)
    assert rel == Release(48, "https://x/VintedMonitor.exe", 7)


@pytest.mark.parametrize("session, build", [
    (feed(), 48),                               # same version
    (feed(), 60),                               # ours is newer
    (feed(), 0),                                # not a GitHub build
    (feed(name="other.zip"), 47),               # no exe in the release
    (feed(status=404), 47),                     # no releases yet
])
def test_nothing_to_offer(session, build):
    assert newer(session, build=build) is None


def test_no_internet_is_quiet():
    class Broken:
        def get(self, *a, **k):
            raise ConnectionError("offline")
    assert newer(Broken(), build=47) is None


class Stream:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.headers = data, status, {"content-length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, n):
        for i in range(0, len(self.data), n):
            yield self.data[i:i + n]


def test_download_then_swap(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "MIN_SIZE", 4)
    exe = tmp_path / "VintedMonitor.exe"
    exe.write_bytes(b"MZ old")
    data = b"MZ new version"
    seen = []
    session = type("S", (), {"get": lambda self, *a, **k: Stream(data)})()
    new = download(session, Release(48, "u", len(data)), exe, progress=seen.append)
    assert seen[-1] == 1.0 and exe.read_bytes() == b"MZ old"       # nothing replaced yet
    swap(exe, new)
    assert exe.read_bytes() == data and (tmp_path / "VintedMonitor.exe.old").read_bytes() == b"MZ old"
    cleanup(exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["VintedMonitor.exe"]


@pytest.mark.parametrize("data, size", [(b"<html>error page</html>", 23), (b"MZ cut", 999)])
def test_broken_download_never_replaces_the_program(tmp_path, monkeypatch, data, size):
    monkeypatch.setattr(updater, "MIN_SIZE", 4)
    exe = tmp_path / "VintedMonitor.exe"
    exe.write_bytes(b"MZ old")
    session = type("S", (), {"get": lambda self, *a, **k: Stream(data)})()
    with pytest.raises(UpdateError):
        download(session, Release(48, "u", size), exe)
    assert exe.read_bytes() == b"MZ old" and len(list(tmp_path.iterdir())) == 1


def test_restarted_program_does_not_think_it_is_still_the_old_build(monkeypatch, tmp_path):
    from vinted_monitor import updater
    seen = {}
    monkeypatch.setenv(updater.BUILD_ENV, "1")
    assert updater.current_build() == 1
    monkeypatch.setattr(updater.subprocess, "Popen", lambda *a, **kw: seen.update(kw["env"]))
    updater.restart(tmp_path / "a.exe", [])
    assert updater.BUILD_ENV not in seen
