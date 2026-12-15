"""Six isolated forward accounts. Reuse the exact fill, fee and T+1 engine."""
from statistics import mean
from copy import deepcopy
import math
import pandas as pd

if __package__:
    from . import cloud_simulation as sim
else:
    import cloud_simulation as sim

NAMES = {"A": "原策略修复版", "B": "相对强度", "C": "行业突破", "D": "行业回踩",
         "E": "综合风险预算", "F": "综合＋反馈排序"}
CAPS = {"strong": .85, "warm": .6, "neutral": .3, "cautious": .1, "defensive": 0}


def industry_scan(board, mapping):
    frame = board[["code", "pct_chg", "amount"]].copy()
    frame["industry"] = frame.code.map(mapping)
    frame["up"] = frame.pct_chg.gt(0)
    groups = frame.groupby("industry").agg(size=("code", "count"), breadth=("up", "mean"),
                                            median=("pct_chg", "median"), amount=("amount", "sum"))
    groups = groups[groups["size"] >= 5].copy()
    groups["strength"] = (groups["median"].rank(pct=True) * .55 + groups.breadth.rank(pct=True) * .35
                          + groups.amount.rank(pct=True) * .10).round(4)
    return groups.sort_values("strength", ascending=False).to_dict("index")


def candidate_ranks(rows):
    """Rank comparable lookbacks only within the actual deep-analysis set."""
    valid = [r for r in rows if all(r.get("rs_returns", {}).get(str(k)) is not None for k in (5, 20, 60, 120))]
    if not valid:
        return {}
    frame = pd.DataFrame([r["rs_returns"] for r in valid], index=[r["code"] for r in valid])
    weights = pd.Series({"5": .2, "20": .35, "60": .3, "120": .15})
    return (frame.rank(pct=True).mul(weights).sum(axis=1).rank(pct=True) * 100).round(2).to_dict()


def signal(row, rs, sector, variant):
    if not sim.clock.mainboard(row.get("code")) or not row.get("trend_trade_eligible") or row.get("global_market_hard_risk") or rs < 70:
        return None
    price, ma, atr = row["close"], row["ma20"], row["atr14"]
    if not atr or not ma or price <= ma or price > (row.get("no_chase_price") or math.inf):
        return None
    strength = sector.get("strength", 0)
    breakout = (strength >= .7 and price > row["prior_high"] and (row.get("volume_ratio") or 0) >= 1.2)
    pullback = (strength >= .7 and row["recent_low"] <= ma * 1.02 and
                price > row["prior_close"] and price <= ma * 1.05)
    if variant == "B":
        if rs < 85:
            return None
        kind = "相对强度"
    elif variant in ("C", "E", "F") and breakout:
        kind = "行业突破"
    elif variant in ("D", "E", "F") and pullback:
        kind = "回踩转强"
    else:
        return None
    score = rs / 10 + (0 if variant == "B" else strength)
    if variant == "F":
        score += max(-.5, min(.5, row.get("shadow_bonus") or 0))
    stop = max(price - 2 * atr, price * .94)
    if kind == "回踩转强":
        stop = max(stop, row["recent_low"] - .2 * atr)
    if kind == "行业突破":
        stop = max(stop, row["prior_high"] - .5 * atr)
    if stop >= price:
        return None
    cap = min(price * 1.01, row.get("no_chase_price") or math.inf)
    # Signal-time ceiling and stop stay fixed through the later execution quote.
    return dict(row, score=round(score, 3), strategy_kind=kind, is_buyable_now=True,
                buy_signal_key="pullback_buy" if kind == "回踩转强" else "breakout_buy",
                buy_signal_label=kind, status_key="watch", buyable_price=price,
                breakout_buy_upper_price=cap, buyable_price_upper=cap, invalid_price=stop,
                context_position_multiplier=1, market_context_block_buy=False,
                resistance_price=(row["prior_high"] if kind == "回踩转强" and row["prior_high"] > price
                                  else price + (price - stop) * 2.5))


def risk_quantity(state, stock, price, quantity, equity, budget):
    stop, take = sim._stop_take_prices(stock, price, state)
    positions = state["positions"]
    invested = sum(p["quantity"] * budget["marks"][c] for c, p in positions.items())
    industry = sum(p["quantity"] * budget["marks"][c] for c, p in positions.items()
                   if p.get("industry") == stock.get("industry"))
    open_risk = sum(max(0, budget["marks"][c] - p["stopLossPrice"] * (1 - sim.SELL_SLIPPAGE_PCT))
                    * p["quantity"] + sim._fees("sell", p["stopLossPrice"] * p["quantity"])["total"]
                    for c, p in positions.items())
    drawdown = 1 - equity / max(equity, budget["peak"])
    if drawdown >= .08 or not stock.get("industry"):
        return 0
    risk = min(equity * (.0025 if drawdown >= .05 else .005), .02 * equity - open_risk)
    available = min(.3 * equity - industry, equity * budget["cap"] - invested)
    quantity = min(quantity, int(max(0, available) / price / 100) * 100)
    while quantity >= 100:
        cost = quantity * price + sim._fees("buy", quantity * price)["total"]
        loss_exit = stop * quantity * (1 - sim.SELL_SLIPPAGE_PCT)
        gain_exit = take * quantity * (1 - sim.SELL_SLIPPAGE_PCT)
        loss = cost - loss_exit + sim._fees("sell", loss_exit)["total"]
        gain = gain_exit - sim._fees("sell", gain_exit)["total"] - cost
        if 0 < loss <= risk and gain >= 1.5 * loss:
            return quantity
        quantity -= 100
    return 0


def summary(key, account, marks):
    state = account["state"]
    pos = state["positions"]
    fresh = all(marks.get(c) for c in pos)
    equity = state["cash"] + sum(marks[c] * p["quantity"] for c, p in pos.items()) if fresh else None
    if fresh:
        account["peak"] = max(account["peak"], equity)
        account["drawdown"] = max(account["drawdown"], (1 - equity / account["peak"]) * 100)
    pnl = [t["realizedPnl"] for t in state["trades"] if t["type"] == "sell"]
    wins, losses = [v for v in pnl if v > 0], [-v for v in pnl if v < 0]
    return {"key": key, "name": NAMES[key], "equity": round(equity, 2) if fresh else None,
            "return_pct": round((equity / sim.INITIAL_CASH - 1)*100, 3) if fresh else None,
            "max_drawdown_pct": round(account["drawdown"], 3), "positions": len(pos),
            "closed": len(pnl), "win_pct": round(100 * len(wins) / len(pnl), 2) if pnl else None,
            "payoff": round(mean(wins) / mean(losses), 2) if wins and losses else None,
            "fees": round(sum(t["fees"]["total"] for t in state["trades"]), 2),
            "names": [p["name"] for p in pos.values()], "signals": account["signals"],
            "recent": [{k: t.get(k) for k in ("code","name","type","at","signalAt","quoteAt","price","quantity","reason","realizedPnl")}
                       for t in state["trades"][:5]]}


def compare_feedback(rows):
    """A paired diagnostic only. Do not switch the production strategy."""
    by_key = {r["key"]: r for r in rows}
    base, trial = by_key["E"], by_key["F"]
    metrics = ("return_pct", "return_20", "return_60")
    if any(r.get(k) is None for r in (base, trial) for k in metrics):
        return "等待完整的 20 日与 60 日对照数据"
    if min(base["closed"], trial["closed"]) < 20:
        return "等待 E、F 各完成至少 20 笔交易"
    if trial["return_pct"] <= 0 or any(trial[k] <= base[k] for k in metrics):
        return "反馈排序暂未同时实现累计盈利和多周期超额收益"
    if trial["max_drawdown_pct"] > base["max_drawdown_pct"]:
        return "反馈排序收益较高，但最大回撤更大"
    return "反馈排序通过初筛，继续独立验证"


def advance(payload, lab):
    if payload["source_status"].get("fallback"):
        return lab
    if lab and lab["last"] >= payload["generated_at"]:
        payload["strategy_comparison"] = lab["comparison"]
        return lab
    rows = [r for r in payload["research_rows"] if sim.clock.mainboard(r.get("code"))]
    sectors = payload["universe_scan"].get("industry_strength", {})
    ranks = candidate_ranks(rows)
    marks = {r["code"]: r.get("live_quote_price") for r in [*rows, *payload["holdings"].values()]
             if r.get("live_quote_date") == payload["as_of_date"]}
    cap = CAPS.get(payload["universe_scan"]["market_environment"].get("regime"), 0)
    lab = deepcopy(lab) if lab else {"start": payload["generated_at"], "accounts": {}, "base": {}, "daily": {}}
    result = []
    for key in NAMES:
        account = lab["accounts"].setdefault(key, {"state": sim.default_simulation(), "peak": sim.INITIAL_CASH, "drawdown": 0})
        current = dict(payload, variant=key)
        if key != "A":
            candidates = []
            for row in rows:
                item = signal(row, ranks.get(row["code"], 0), sectors.get(row.get("industry"), {}), key)
                if item:
                    candidates.append(item)
            current["stocks"] = sorted(candidates, key=lambda r: -r["score"])
            if key in ("E", "F"):
                current["budget"] = {"marks": marks, "peak": account["peak"], "cap": cap}
        account["signals"] = sum(sim._actionable(r) for r in current["stocks"])
        state = sim.run_cloud_simulation(current, account["state"])
        account["state"] = state
        result.append(summary(key, account, marks))
    benchmarks = {}
    for label, value in payload.get("benchmark_prices", {}).items():
        if value and value > 0:
            base = lab["base"].setdefault(label, value)
            benchmarks[label] = round((value / base - 1)*100, 3)
    day = payload["as_of_date"]
    if payload["generated_at"][:10] == day and payload["generated_at"][11:16] >= "15:00":
        lab["daily"][day] = {r["key"]: r["equity"] for r in result}
    # Exclude any previous-calendar-day valuation at a pre-open launch.
    if lab["start"][:10] > day:
        lab["daily"].pop(day, None)
    for period in (20, 60):
        start = sim.clock.shift(day, -period)
        prior = lab["daily"].get(start, {})
        for row in result:
            base = prior.get(row["key"])
            row[f"return_{period}"] = round(100 * (row["equity"]/base - 1), 2) if base and row["equity"] else None
    comparison = {"start": lab["start"], "rows": result, "cap": cap, "rs_count": len(ranks),
                  "feedback_review": compare_feedback(result),
                  "sectors": len(sectors), "benchmarks": benchmarks, "sessions": len(lab["daily"])}
    lab["last"] = payload["generated_at"]
    lab["comparison"] = payload["strategy_comparison"] = comparison
    return lab
