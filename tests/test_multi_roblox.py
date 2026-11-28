from __future__ import annotations

import threading
import uuid

from dragonmacro.multi_roblox.launcher import (
    build_roblox_uri,
    parse_private_server_or_place,
)
from dragonmacro.multi_roblox.mutex import MultiRobloxMutex, probe_external_mutex
from dragonmacro.multi_roblox.windows import compute_tile_layout


def test_mutex_acquire_conflict_and_release():
    test_name = f"DragonMacroTestMutex_{uuid.uuid4().hex[:10]}"
    assert probe_external_mutex(test_name) == "ABSENT"

    m1 = MultiRobloxMutex(mutex_name=test_name)
    st1 = m1.acquire()
    assert st1.owned is True
    assert st1.state == "OWNED"

    # Windows mutexes allow re-entry on the same thread; verify conflict from another thread.
    probe_result: list[str] = []
    conflict_result: list[str] = []

    def check_from_other_thread() -> None:
        probe_result.append(probe_external_mutex(test_name))
        m2 = MultiRobloxMutex(mutex_name=test_name)
        st2 = m2.acquire()
        conflict_result.append(st2.state)
        assert st2.owned is False
        m2.release()

    t = threading.Thread(target=check_from_other_thread)
    t.start()
    t.join(timeout=5)

    assert probe_result == ["EXISTS_LOCKED"]
    assert conflict_result == ["CONFLICT"]

    rel = m1.release()
    assert rel.owned is False
    assert rel.state == "INACTIVE"

    # After release, another thread must be able to acquire cleanly.
    reacq: list[bool] = []

    def reacquire_from_other_thread() -> None:
        m3 = MultiRobloxMutex(mutex_name=test_name)
        st3 = m3.acquire()
        reacq.append(st3.owned)
        m3.release()

    t2 = threading.Thread(target=reacquire_from_other_thread)
    t2.start()
    t2.join(timeout=5)
    assert reacq == [True]


def test_private_server_parser_and_uri_builder():
    t1 = parse_private_server_or_place("8304191830", "https://www.roblox.com/games/8304191830/Anime-Adventures?privateServerLinkCode=123456789")
    assert t1.place_id == "8304191830"
    assert t1.link_code == "123456789"
    assert build_roblox_uri(t1) == "roblox://experiences/start?placeId=8304191830&linkCode=123456789"

    t2 = parse_private_server_or_place("8304191830", "https://www.roblox.com/share?code=abcDEF123&type=Server")
    assert t2.share_code == "abcDEF123"
    assert build_roblox_uri(t2) == "https://www.roblox.com/share?code=abcDEF123&type=Server"

    t3 = parse_private_server_or_place("8304191830")
    assert build_roblox_uri(t3) == "roblox://experiences/start?placeId=8304191830"


def test_tile_layout_non_overlapping():
    slots = compute_tile_layout(4, cols=2, margin=10, work_area=(0, 0, 1920, 1040))
    assert len(slots) == 4
    for x, y, w, h in slots:
        assert x >= 0 and y >= 0
        assert x + w <= 1920
        assert y + h <= 1040
    # Top-left and top-right must not overlap horizontally
    assert slots[0][0] + slots[0][2] <= slots[1][0]
    # Top-left and bottom-left must not overlap vertically
    assert slots[0][1] + slots[0][3] <= slots[2][1]
