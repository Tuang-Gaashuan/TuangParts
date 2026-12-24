"""按采购倍数和历史阶梯，寻找够到券门槛的单行或组合增量。金额均为整数分。"""
from bisect import bisect_left
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def _increments(row, part, gap, drop):
    n, step = row["actual"], row["multiple"]
    upper = min(n + 10000, int(part["stock"]), 10_000_000)
    if not row.get("entered"):
        # 小批开关、连接器等常需再加几包才够门槛。扩展部分最多五包、100 件，
        # 且只在已核价的当前阶梯内试算，不为凑券跨入未知的价格档。
        upper = min(upper, n + max(n, min(5 * step, 100)))
    if n + step > upper:
        return {}
    # 已核价行按实际行小计还原单价，跨阶梯时只套用历史价格的比例变化。
    # 保留有理数，避免半分边界被浮点运算推到门槛另一侧。
    tiers = {}
    for tier in part["tiers"]:
        ladder = int(tier["ladder"])
        if 0 < ladder <= upper:
            tiers.setdefault(ladder, tier.get("priceAfterDiscount"))
    levels = sorted(tiers)
    factor = 100 - drop
    if row.get("entered"):
        current = tiers[max(ladder for ladder in levels if ladder <= n)]
        factor = Fraction(row["amountCents"], n) / Fraction(Decimal(str(current)))
    increments = {}
    for ladder, ceiling in zip(levels, levels[1:] + [upper + 1]):
        first = (max(n + step, ladder) + step - 1) // step * step
        if not row.get("entered") and ladder > n:
            ceiling = min(ceiling, 2 * n + 1)
        if first >= ceiling:
            continue
        try:
            unit = Fraction(Decimal(str(tiers[ladder]))) * factor
        except (InvalidOperation, ValueError, OverflowError):
            continue
        if unit <= 0:
            continue
        num, den = unit.numerator, unit.denominator
        for qty in range(first, ceiling, step):
            total = (2 * qty * num + den) // (2 * den)
            if total > 1_000_000_000:
                break
            delta = total - row["amountCents"]
            if delta > 0:
                increments.setdefault(delta, qty)
            if delta >= gap:
                break  # 本阶梯后续增量只会更贵，但仍需检查下一阶梯
    return increments


def _spread(values, limit):
    """大额批次只压缩中间状态，保留两端。所有返回结果仍须逐笔复算。"""
    if len(values) <= limit:
        return values
    return [values[i * (len(values) - 1) // (limit - 1)] for i in range(limit)]


def options(rows, parts, gap, face, drop=0, *, combine=False):
    """返回每行独立保券的最小价差，以及一组可能更省的多行增量。

    每个增量是 (编码, 新实购量, 新行小计与原行小计之差)。多行不重复使用同一编码。
    """
    singles = []
    partials = []
    for row in rows:
        code = row["code"]
        increases = _increments(row, parts[code], gap, drop)
        best = min((d for d in increases if gap <= d < face), default=None)
        if best is not None:
            singles.append(((code, increases[best], best),))
        if combine and len(rows) > 1:
            partial = sorted(d for d in increases if d < gap)
            if partial:
                partials.append((code, row["actual"], partial, increases))
    if len(partials) < 2 or any(plan[0][2] == gap for plan in singles):
        return singles, None

    # 逐个编码合并尚未达标的增量。先在完整增量表中找够到余差的最小项，
    # 再为下一个编码保留有限状态，以免 100 行大批量商品拖慢核价。
    pending = {0: (0, 0, ())}
    winner = None
    ceiling = min((plan[0][2] for plan in singles), default=face)
    for code, actual, amounts, qty in partials:
        updated = pending.copy()
        sample = _spread(amounts, 48)
        for total, (count, extra, changes) in pending.items():
            pos = bisect_left(amounts, gap - total)
            if pos < len(amounts):
                d = amounts[pos]
                if total + d < ceiling:
                    candidate = (total + d, count + 1, extra + qty[d] - actual,
                                 changes + ((code, qty[d], d),))
                    if winner is None or candidate < winner:
                        winner = candidate
            for d in sample:
                if total + d >= gap:
                    break
                rank = (count + 1, extra + qty[d] - actual)
                other = updated.get(total + d)
                if other is None or rank < other[:2]:
                    updated[total + d] = (*rank, changes + ((code, qty[d], d),))
        pending = {k: updated[k] for k in _spread(sorted(updated), 384)}
    return singles, winner[-1] if winner else None
