"""页序判定内核测试。"""

from __future__ import annotations

import hashlib

from app.ingestion.ordering import (
    ORDER_SOURCE_CONTENT,
    ORDER_SOURCE_FILENAME,
    evaluate_content,
    extract_page_number,
    filename_order,
    filename_order_determinable,
    multi_image_checksum,
    natural_sort_key,
    plan_order,
)


def test_natural_sort_orders_numeric_segments() -> None:
    names = ["page10.png", "page2.png", "page1.png"]
    ordered = [names[index] for index in filename_order(names)]
    assert ordered == ["page1.png", "page2.png", "page10.png"]


def test_extract_page_number_patterns() -> None:
    assert extract_page_number("第 5 页") == 5
    assert extract_page_number("Page 12") == 12
    assert extract_page_number("3 / 20") == 3
    assert extract_page_number("- 7 -") == 7


def test_extract_page_number_ignores_rule_numbers() -> None:
    assert extract_page_number("3 人游戏") is None
    assert extract_page_number("玩家 2 名") is None
    assert extract_page_number("2024") is None


def test_plan_order_by_page_numbers() -> None:
    plan = plan_order(
        ["page3.png", "page1.png", "page2.png"],
        [[3], [1], [2]],
    )
    assert plan is not None
    assert plan.order == [1, 2, 0]
    assert plan.page_numbers == [1, 2, 3]
    assert plan.source == ORDER_SOURCE_CONTENT


def test_plan_order_inserts_unnumbered_before_first_anchor() -> None:
    plan = plan_order(["cover.png", "page2.png", "page3.png"], [[], [2], [3]])
    assert plan is not None
    assert plan.order == [0, 1, 2]


def test_plan_order_inserts_unnumbered_after_last_anchor() -> None:
    plan = plan_order(["page1.png", "page2.png", "zzz.png"], [[1], [2], []])
    assert plan is not None
    assert plan.order == [0, 1, 2]


def test_plan_order_keeps_same_gap_filename_order() -> None:
    plan = plan_order(
        ["page1.png", "page2a.png", "page2b.png", "page3.png"],
        [[1], [], [], [3]],
    )
    assert plan is not None
    assert plan.order == [0, 1, 2, 3]


def test_duplicate_page_numbers_are_conflict() -> None:
    usable, conflict = evaluate_content([[1], [1]])
    assert usable is False
    assert conflict is True


def test_page_number_greater_than_image_count_is_allowed() -> None:
    plan = plan_order(["a.png", "b.png", "c.png"], [[1], [57], [58]])
    assert plan is not None
    assert plan.order == [0, 1, 2]
    assert plan.page_numbers == [1, 57, 58]


def test_single_anchor_falls_back_to_filename() -> None:
    usable, conflict = evaluate_content([[], [2]])
    assert usable is False
    assert conflict is True

    plan = plan_order(["page1.png", "page2.png"], [[], [2]])
    assert plan is not None
    assert plan.source == ORDER_SOURCE_FILENAME
    assert plan.order == [0, 1]


def test_filename_order_is_determinable() -> None:
    assert filename_order_determinable(["page1.png", "page10.png", "page2.png"]) is True
    assert filename_order_determinable(["cover.png", "back.png"]) is False


def test_filename_order_falls_back_when_page_numbers_conflict() -> None:
    plan = plan_order(["a2.png", "a1.png"], [[5], [5]])
    assert plan is not None
    assert plan.source == ORDER_SOURCE_FILENAME
    assert plan.order == [1, 0]
    assert plan.content_conflict is True
    assert plan.page_numbers == [None, None]


def test_filename_order_is_ambiguous_without_digits() -> None:
    assert plan_order(["cover.png", "back.png"], [[], []]) is None


HASH_NAMES = [
    "0932a4bcbbe5d1165bd1ae85dfa1742e.jpg",
    "20f1ac40a27abe6435ae2574f133549c.jpg",
    "257d5d90f18a94c20c6408811df5c3ac.jpg",
    "30455005da46b0989195d277b76f1ed5.jpg",
    "3982675177a59589ed8e994965161de9.jpg",
    "52773f959ec779120e32f7b8db1b196d.jpg",
    "53a53aa07059bbca1a669b5da9b6f4a6.jpg",
    "68227f5323d6ffb5ac0814c1cc8c40eb.jpg",
    "6a92eef2efcc3d620cfbf7535bb86afe.jpg",
    "81f4a261ade00f49871c8ff706a2a781.jpg",
    "bc9886637c0e5e8d0644858a38a700c0.jpg",
    "ff9dc54b52a3c7f4b05c2e7edd9cba29.jpg",
]


def test_filename_order_rejects_hash_like_names() -> None:
    assert filename_order_determinable(HASH_NAMES) is False


def test_hash_names_without_page_numbers_go_to_confirmation() -> None:
    assert plan_order(HASH_NAMES, [[] for _ in HASH_NAMES]) is None


def test_filename_order_accepts_short_page_names() -> None:
    assert filename_order_determinable(["01.jpg", "02.jpg", "10.jpg"]) is True
    assert filename_order_determinable(["scan_004.png", "scan_005.png"]) is True


def test_filename_order_rejects_long_names() -> None:
    names = ["boardgame_rulebook_page_0001.png", "boardgame_rulebook_page_0002.png"]
    assert filename_order_determinable(names) is False


def test_filename_order_rejects_many_digit_groups() -> None:
    names = ["2024_01_01_page1.png", "2024_01_01_page2.png"]
    assert filename_order_determinable(names) is False


def test_single_unnumbered_page_fills_missing_page() -> None:
    plan = plan_order(["a.png", "b.png", "c.png"], [[2], [], [3]])

    assert plan is not None
    assert plan.order == [1, 0, 2]
    assert plan.page_numbers == [1, 2, 3]


def test_single_unnumbered_page_keeps_filename_insertion_when_two_pages_missing() -> None:
    plan = plan_order(["a.png", "b.png", "c.png", "d.png"], [[2], [], [], [5]])

    assert plan is not None
    assert plan.page_numbers.count(None) == 2


def test_same_name_files_use_submission_index() -> None:
    assert filename_order_determinable(["page.png", "page.png"]) is False
    assert filename_order(["page.png", "page.png"]) == [0, 1]
    assert sorted([0, 1], key=lambda index: natural_sort_key("page.png", index)) == [0, 1]


def test_checksum_is_order_independent() -> None:
    digests = [hashlib.sha256(b"a").digest(), hashlib.sha256(b"b").digest()]
    assert multi_image_checksum(digests) == multi_image_checksum(list(reversed(digests)))


def test_checksum_ignores_filenames() -> None:
    digests = [hashlib.sha256(b"a").digest(), hashlib.sha256(b"b").digest()]
    assert multi_image_checksum(digests) == multi_image_checksum(digests)


def test_checksum_differs_for_different_image_sets() -> None:
    first = [hashlib.sha256(b"a").digest()]
    second = [hashlib.sha256(b"b").digest()]
    assert multi_image_checksum(first) != multi_image_checksum(second)
