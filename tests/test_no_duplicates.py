import io
import random
import socket

from PIL import Image

from vinted_monitor.app import run_once
from vinted_monitor.photos import image_hash, similar
from vinted_monitor.single_instance import acquire
from vinted_monitor.store import Store
from vinted_monitor.telegram import TelegramError
from test_app import L, NOW, make


def write_img(path, color, size=(400, 300), noise=0):
    """Photo-like picture: a gradient background with an object in a colour-dependent place."""
    from PIL import ImageDraw
    img = Image.new("RGB", size)
    for y in range(size[1]):
        for x in range(0, size[0], 4):
            img.paste((x * 255 // size[0], y * 255 // size[1], 128), (x, y, x + 4, y + 1))
    d = ImageDraw.Draw(img)
    off = color[0] % 150
    d.ellipse((40 + off, 40, 220 + off, 240), fill=color)
    d.rectangle((260 - off // 2, 60, 360 - off // 2, 200), fill=tuple(255 - c for c in color))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=95 - noise)


def test_relisted_item_with_same_text_skipped(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    assert run_once(cfg, deps, NOW) == 1
    vinted.items = [L(2)]  # same seller relists: new id, same title/price/description
    assert run_once(cfg, deps, NOW) == 0
    assert len(tg.posts) == 1


def test_same_photo_different_text_skipped(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])

    def save(urls, dest, session, sleep=None):
        p = dest / "1.jpg"
        write_img(p, (200, 30, 90))
        return [p]
    deps.save_photos = save
    assert run_once(cfg, deps, NOW) == 1
    vinted.items = [L(2, title="Rose hoodie for women", price_eur=25.0)]
    vinted.extra = {2: {"description": "Completely different words here about a lovely hoodie."}}
    assert run_once(cfg, deps, NOW) == 0
    assert len(tg.posts) == 1


def test_different_items_both_posted(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1), L(2, title="Black leggings women", price_eur=20.0)])
    vinted.extra = {2: {"description": "High-rise black leggings with a hidden pocket, great for yoga."}}
    assert run_once(cfg, deps, NOW) == 2


def test_rejected_by_telegram_is_retried_once_fixed(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1)])
    real = tg.post

    def fail(*a):
        raise TelegramError("Bad Request: chat not found")
    tg.post = fail
    assert run_once(cfg, deps, NOW) == 0
    tg.post = real
    assert run_once(cfg, deps, NOW) == 1
    assert run_once(cfg, deps, NOW) == 0


def test_unknown_delivery_is_never_reposted(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1)])
    attempts = []

    def timeout(*a):
        attempts.append(1)
        raise ConnectionError("read timed out")
    tg.post = timeout
    run_once(cfg, deps, NOW)
    run_once(cfg, deps, NOW)
    assert len(attempts) == 1
    assert any("не знаю, дошло ли" in w for w in tg.warnings)


def test_image_hash_same_picture_resaved(tmp_path):
    write_img(tmp_path / "a.jpg", (10, 120, 200))
    write_img(tmp_path / "b.jpg", (10, 120, 200), noise=15)   # recompressed copy
    write_img(tmp_path / "c.jpg", (220, 220, 40))
    a, b, c = (image_hash(tmp_path / n) for n in ("a.jpg", "b.jpg", "c.jpg"))
    assert similar(a, b)
    assert not similar(a, c)
    assert image_hash(tmp_path / "missing.jpg") is None


def test_fingerprints_persist(tmp_path):
    Store(tmp_path / "s.db").add_fingerprint("abc")
    assert Store(tmp_path / "s.db").has_fingerprint("abc")


def test_second_instance_refused():
    port = 0
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    first = acquire(port)
    try:
        assert first is not None
        assert acquire(port) is None
    finally:
        first.close()
