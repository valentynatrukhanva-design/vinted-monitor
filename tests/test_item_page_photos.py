import json

from vinted_monitor.vinted_parse import parse_item_page


def flight_page(photos, description="Soft pink hoodie, worn twice."):
    row = ["$", "div", None, {"item": {"id": 7, "title": "Hoodie", "description": description,
                                       "photos": photos}}]
    chunk = "1a:" + json.dumps(row) + "\n"
    push = json.dumps([1, chunk])
    ld = {"@type": "Product", "name": "Hoodie", "description": "short ld",
          "image": "https://images1.vinted.net/t/z/f800/only.jpeg"}
    return (f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head>'
            f'<body><script>self.__next_f.push([0])</script><script>self.__next_f.push({push})</script></body></html>')


def test_all_photos_from_flight_data_full_size_first():
    photos = [
        {"id": 1, "url": "https://i/t/a/f800/1.jpeg", "full_size_url": "https://i/tc/a/1.jpeg", "is_main": True},
        {"id": 2, "url": "https://i/t/b/f800/2.jpeg", "full_size_url": "https://i/tc/b/2.jpeg"},
        {"id": 3, "url": "https://i/t/c/f800/3.jpeg"},
        {"id": 4, "url": "https://i/t/d/f800/4.jpeg"},
    ]
    data = parse_item_page(flight_page(photos))
    assert data["photo_urls"] == ["https://i/tc/a/1.jpeg", "https://i/tc/b/2.jpeg",
                                  "https://i/t/c/f800/3.jpeg", "https://i/t/d/f800/4.jpeg"]
    assert data["description"] == "Soft pink hoodie, worn twice."


def test_gallery_img_tags_when_no_flight_data():
    html = (
        '<script type="application/ld+json">{"@type":"Product","description":"Nice","image":"https://i/t/a/f800/1.jpeg"}</script>'
        '<div><img data-testid="item-photo-1--img" src="https://i/t/a/f800/1.jpeg?s=x" alt=""></div>'
        '<div><img alt="" data-testid="item-photo-2--img" src="https://i/t/b/f800/2.jpeg?s=y"></div>'
        '<div><img data-testid="item-photo-2--img" src="https://i/t/b/f800/2.jpeg?s=y"></div>'
        '<div><img data-testid="item-photo-3--img" src="https://i/t/c/f800/3.jpeg"></div>'
        '<div><img data-testid="feed-item--image" src="https://i/t/other/310x430/9.jpeg"></div>'
    )
    data = parse_item_page(html)
    assert data["photo_urls"] == ["https://i/t/a/f800/1.jpeg?s=x", "https://i/t/b/f800/2.jpeg?s=y",
                                  "https://i/t/c/f800/3.jpeg"]
    assert data["description"] == "Nice"


def test_recommended_items_not_mixed_in():
    other = [{"id": 99, "url": "https://i/t/x/f800/99.jpeg"}]
    mine = [{"id": i, "url": f"https://i/t/m/f800/{i}.jpeg"} for i in range(1, 6)]
    row1 = ["$", "div", None, {"items": [{"id": 50, "title": "Other", "photos": other}]}]
    row2 = ["$", "div", None, {"item": {"id": 7, "title": "Mine", "description": "d", "photos": mine}}]
    pushes = "".join(f"<script>self.__next_f.push({json.dumps([1, f'{n}:' + json.dumps(r) + chr(10)])})</script>"
                     for n, r in (("2b", row1), ("2c", row2)))
    data = parse_item_page(pushes, item_id=7)
    assert len(data["photo_urls"]) == 5 and "99.jpeg" not in " ".join(data["photo_urls"])
