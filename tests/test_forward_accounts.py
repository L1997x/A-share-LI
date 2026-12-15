import unittest
from unittest.mock import patch
from copy import deepcopy

from scripts import cloud_simulation as engine
from scripts import market_clock as clock
from scripts import strategy_lab as lab
from scripts import generate_pool as pool
from tests.test_cloud_simulation import payload


def snapshot(day="2026-07-14", at="10:00:00", price=49, score=9, code="600001"):
    phase = "afternoon_risk" if at.startswith("14") else "morning_entry"
    d = payload(f"{day}T{at}+08:00", phase, price, score=score, signal="pullback_buy")
    r = d["stocks"][0]
    r.update(code=code, rs_returns={"5": 2, "20": 8, "60": 12, "120": 7}, ma20=48,
             prior_high=48.8, prior_close=48.5, volume_ratio=1.6, recent_low=47.9,
             industry="11", atr14=1, shadow_bonus=0.2)
    d.update(holdings={}, research_rows=[dict(r)], disable_atr_trial=True)
    d["universe_scan"]["industry_strength"] = {"11": {"strength": .9}}
    return d


class ForwardTests(unittest.TestCase):
    def test_no_reward_for_merely_losing_less(self):
        base = dict(key="E", return_pct=-4, return_20=-3, return_60=-4, closed=22, max_drawdown_pct=5)
        trial = dict(base, key="F", return_pct=-1, return_20=-1, return_60=-1)
        self.assertNotIn("通过初筛", lab.compare_feedback([base, trial]))
        trial["return_pct"] = 1
        trial["max_drawdown_pct"] = 7
        self.assertIn("回撤更大", lab.compare_feedback([base, trial]))
        trial["max_drawdown_pct"] = 4
        self.assertIn("通过初筛", lab.compare_feedback([base, trial]))

    def test_backup_fund_flow_uses_public_interface(self):
        import pandas as pd
        frame = pd.DataFrame([{"股票代码":"000001","股票简称":"测试股份","净额":"1亿","成交额":"5亿","资金流入净额":"-2万"}])
        with patch("akshare.stock_fund_flow_individual_ths", return_value=frame, create=True):
            self.assertEqual(pool.fetch_ths_fund_flow_rank("today")["000001"]["fund_today_main_net_pct"], 20)
            self.assertEqual(pool.fetch_ths_fund_flow_rank("5d")["000001"]["fund_5d_main_net"], -20000)

    def test_mainboard_only_in_every_account(self):
        for code in ("300001", "301111", "688001", "920001", "510300", "900901", "60000", "000001x"):
            d = snapshot(code=code)
            self.assertFalse(engine.run_cloud_simulation(d)["trades"])
            for account in lab.advance(d, {})["accounts"].values():
                self.assertFalse(account["state"]["trades"])
                self.assertFalse(account["state"]["pendingBuyOrders"])
        for code in ["000001","001001","002001","003001","600001","601001","603001","605001"]:
            self.assertTrue(clock.mainboard(code))

    def test_closed_exchange_and_holidays(self):
        for d in (snapshot("2026-10-01"), snapshot(at="12:49:00"), snapshot(at="14:58:00"),
                  snapshot("2026-07-18"), snapshot("2026-10-04")):
            self.assertFalse(engine.run_cloud_simulation(d)["trades"])
        d = snapshot()
        d["as_of_date"] = "2026-07-13"
        self.assertFalse(clock.can_trade(d))
        self.assertEqual(clock.shift("2026-09-30", 1), "2026-10-08")
        self.assertEqual(clock.elapsed("2026-09-30", "2026-10-09"), 2)

    def test_requires_executable_new_quote(self):
        for change in [{"live_quote_date":"2026-07-13"}, {"live_quote_time":"09:57:00"},
                       {"ask":0},{"quote_status":"mark_only"},{"volume":0},{"live_quote_time":"10:00:03"}]:
            d = snapshot()
            d["stocks"][0].update(change)
            self.assertFalse(engine.run_cloud_simulation(d)["trades"])
        d = snapshot()
        d["signal_at"] = d["generated_at"]
        self.assertFalse(engine.run_cloud_simulation(d)["trades"])

    def test_no_reusing_review_price(self):
        state = engine.run_cloud_simulation(snapshot())
        d = snapshot("2026-07-15", price=40)
        d["review"]["records"] = [dict(d["stocks"][0], latest_date="2026-07-14")]
        d["stocks"] = []
        state = engine.run_cloud_simulation(d, state)
        self.assertIn("600001", state["positions"])
        self.assertEqual(state["diagnostics"]["blockedMarks"], ["600001"])

    def test_missing_score_does_not_hide_a_real_stop(self):
        state = engine.run_cloud_simulation(snapshot())
        d = snapshot("2026-07-15", price=40)
        d["holdings"]["600001"] = dict(d["stocks"].pop(), score=None)
        state = engine.run_cloud_simulation(d, state)
        self.assertFalse(state["positions"])
        self.assertIn("硬止损", state["trades"][0]["reason"])

    def test_streak_counts_distinct_consecutive_days(self):
        state = engine.run_cloud_simulation(snapshot())
        for day, at, score in [(15,30,5),(15,42,5),(16,30,None),(17,30,5),(20,30,9),(21,30,5),(22,30,5)]:
            d = snapshot(f"2026-07-{day}", f"14:{at}:00", score=score)
            d["holdings"]["600001"] = d["stocks"].pop()
            state = engine.run_cloud_simulation(d, state)
            self.assertEqual(bool(state["positions"]), day!=22)

    def test_independent_books_and_no_double_fill(self):
        d = snapshot()
        first = lab.advance(d, {})
        self.assertEqual(len(first["accounts"]), 6)
        self.assertEqual(lab.advance(d, first), first)
        self.assertTrue(first["accounts"]["A"]["state"]["trades"])
        self.assertTrue(first["accounts"]["E"]["state"]["trades"])
        first["accounts"]["A"]["state"]["cash"] = 0
        self.assertGreater(first["accounts"]["B"]["state"]["cash"], 0)
        held = first["accounts"]["E"]["state"]["positions"]["600001"]
        self.assertLessEqual(held["costBasis"] - held["quantity"]*held["stopLossPrice"], 500)
        self.assertEqual(held["quantity"] % 100, 0)

    def test_defensive_and_drawdown_pause_budget_accounts(self):
        d = snapshot()
        d["universe_scan"]["market_environment"]["regime"] = "defensive"
        result = lab.advance(d, {})
        for key in ("E","F"):
            self.assertFalse(result["accounts"][key]["state"]["trades"])
        budget = dict(marks={}, cap=.9, peak=110000)
        self.assertEqual(lab.risk_quantity(engine.default_simulation(), d["stocks"][0], 49, 300, 100000, budget), 0)

    def test_fallback_does_not_change_ledger(self):
        d = snapshot()
        a = lab.advance(d, {})
        state = engine.run_cloud_simulation(d)
        old = deepcopy(a)
        d = snapshot("2026-07-15", price=40)
        d["source_status"]["fallback"] = True
        self.assertEqual(lab.advance(d, a), old)
        self.assertEqual(engine.run_cloud_simulation(d, state), state)

    def test_dropped_names_still_count_and_gap_is_not_a_session(self):
        one = snapshot()
        two = snapshot("2026-07-15")
        two["stocks"][0]["code"] = "600002"
        two["outcomes"] = {"600001": {"code":"600001", "close":40, "low":39}}
        with patch.object(pool, "build_feedback_snapshots", return_value=[one,two]):
            f = pool.build_model_feedback([], "2026-07-16")
        self.assertEqual(f["exited_observations"], 1)
        self.assertEqual(f["observation_count"], 1)
        two["as_of_date"] = "2026-08-25"
        self.assertIsNone(pool.future_snapshot_index_for_horizon([one,two],0,1))
