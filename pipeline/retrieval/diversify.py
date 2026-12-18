"""跨場覆蓋：不讓命中最多的一場塞滿 Top-k。"""

from __future__ import annotations

import math


def diversify(scored: list[tuple], top_k: int) -> list[tuple]:
    """scored 為已排序的 (score, row, matched_terms) 清單。

    只有當候選來自兩個以上場次時才套用每場上限 ceil(top_k/2)；
    上限內補不滿時，才放寬補齊。
    """
    if top_k <= 0:
        return []
    meetings = {row["meeting_id"] for _, row, _ in scored if row["meeting_id"]}
    if len(meetings) <= 1:
        return scored[:top_k]

    cap = math.ceil(top_k / 2)
    picked: list[tuple] = []
    picked_idx: set[int] = set()
    counts: dict[str, int] = {}
    for i, (_, row, _) in enumerate(scored):
        if len(picked) >= top_k:
            break
        meeting = row["meeting_id"]
        if counts.get(meeting, 0) < cap:
            picked.append(scored[i])
            picked_idx.add(i)
            counts[meeting] = counts.get(meeting, 0) + 1

    if len(picked) < top_k:
        for i, item in enumerate(scored):
            if len(picked) >= top_k:
                break
            if i not in picked_idx:
                picked.append(item)
    return picked
