"""엘리어트 파동 테스트 — ZigZag 변곡점 · 3대 절대 법칙 · 피보나치 비율 · 참고 스케치.

    python3 -m unittest discover -s tests -v

표준 라이브러리 unittest 만 쓴다. 네트워크는 부르지 않는다 —
_elliott_scene 이 쓰는 캔들 조회(_analysis_candles)는 테스트 안에서 갈아 끼운다.
"""
import importlib
import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="elliott-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ALERTS_WATCH"] = "0"
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A = importlib.import_module("app")

# 3대 법칙을 모두 통과하는 상승 임펄스 — ② 0.500 · ③ 1.618 · ④ 0.382 · ⑤ 1.000
UP5 = [100.0, 140.0, 120.0, 184.72, 160.0, 200.0]
# 같은 모양을 위아래로 뒤집은 하락 임펄스
DOWN5 = [200.0, 160.0, 180.0, 115.28, 140.0, 100.0]


def _rows(closes, t0=1700000000, sec=3600):
    """종가 목록 → [시각, 시, 고, 저, 종, 거래량] 봉 목록(고·저는 종가 기준 조금 넓게)."""
    out = []
    for i, c in enumerate(closes):
        out.append([t0 + i * sec, c, c * 0.9995, c * 1.0005, c, 100.0])
    return out


def _series(steps):
    """[(가격, 봉수), ...] 를 이어 붙여 종가 목록을 만든다(구간마다 선형 이동)."""
    closes = []
    prev = None
    for price, n in steps:
        if prev is None:
            closes.extend([price] * n)
        else:
            for k in range(1, n + 1):
                closes.append(prev + (price - prev) * k / float(n))
        prev = price
    return closes


class ZigZagTest(unittest.TestCase):
    def test_alternates_high_and_low(self):
        closes = _series([(100.0, 3), (120.0, 6), (110.0, 6), (140.0, 8), (130.0, 6), (150.0, 8)])
        piv = A.zigzag_swings(_rows(closes))
        self.assertGreaterEqual(len(piv), 5)
        kinds = [p["k"] for p in piv]
        for a, b in zip(kinds, kinds[1:]):
            self.assertNotEqual(a, b, "변곡점은 고점·저점이 번갈아 나와야 한다: %s" % kinds)
        prices = [round(p["p"], 1) for p in piv]
        # 시작점(100) → 고점 120 → 저점 110 → 고점 140 → 저점 130 → 고점 150
        self.assertAlmostEqual(prices[0], 100.0, places=1)
        self.assertIn(120.0, prices)
        self.assertIn(110.0, prices)
        self.assertIn(140.0, prices)
        self.assertAlmostEqual(prices[-1], 150.0, places=1)

    def test_pivot_index_points_at_the_bar(self):
        closes = _series([(100.0, 3), (120.0, 6), (110.0, 6), (140.0, 8)])
        rows = _rows(closes)
        piv = A.zigzag_swings(rows)
        for p in piv:
            self.assertTrue(0 <= p["i"] < len(rows))
            self.assertAlmostEqual(rows[p["i"]][4], p["p"], places=6)

    def test_flat_market_gives_no_swings(self):
        self.assertEqual(A.zigzag_swings(_rows([100.0] * 30)), [])
        self.assertEqual(A.zigzag_swings([]), [])
        self.assertEqual(A.zigzag_swings(_rows([100.0, 101.0])), [])

    def test_bad_prices_are_ignored(self):
        rows = _rows([100.0] * 10)
        rows[3][4] = 0
        self.assertEqual(A.zigzag_swings(rows), [])


class LawsTest(unittest.TestCase):
    def test_valid_up_impulse_passes(self):
        r = A.elliott5_check(UP5)
        self.assertTrue(r["ready"])
        self.assertEqual(r["dir"], "up")
        self.assertTrue(r["ok"])
        self.assertEqual(r["violations"], [])

    def test_valid_down_impulse_passes(self):
        r = A.elliott5_check(DOWN5)
        self.assertEqual(r["dir"], "down")
        self.assertTrue(r["ok"], r["violations"])
        self.assertEqual(r["violations"], [])

    def test_rule1_wave2_break_up(self):
        r = A.elliott5_check([100.0, 140.0, 99.0, 184.72, 160.0, 200.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["w2_break"])

    def test_rule1_wave2_break_down(self):
        r = A.elliott5_check([200.0, 160.0, 201.0, 115.28, 140.0, 100.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["w2_break"])

    def test_rule2_wave3_shortest(self):
        # 3파 10 — 1파 40, 5파 55 보다 짧다
        r = A.elliott5_check([100.0, 140.0, 120.0, 130.0, 145.0, 200.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["w3_shortest"])

    def test_rule3_wave1_4_overlap_up(self):
        r = A.elliott5_check([100.0, 140.0, 120.0, 190.0, 135.0, 200.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["w14_overlap"])

    def test_rule3_wave1_4_overlap_down(self):
        r = A.elliott5_check([200.0, 160.0, 180.0, 110.0, 165.0, 100.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["w14_overlap"])

    def test_several_violations_are_all_reported(self):
        r = A.elliott5_check([100.0, 140.0, 90.0, 130.0, 95.0, 200.0])
        rules = [v["rule"] for v in r["violations"]]
        self.assertIn("w2_break", rules)
        self.assertIn("w14_overlap", rules)
        self.assertFalse(r["ok"])

    def test_count_must_be_six(self):
        self.assertFalse(A.elliott5_check(UP5[:5])["ready"])
        self.assertFalse(A.elliott5_check(None)["ready"])

    def test_direction_from_first_leg(self):
        self.assertEqual(A.elliott_dir(100, 101), "up")
        self.assertEqual(A.elliott_dir(101, 100), "down")
        self.assertEqual(A.elliott_dir(100, 100), "flat")


class FibTest(unittest.TestCase):
    def test_labels_snap_to_fibonacci(self):
        self.assertEqual(A.fib_label(0.6170), "0.618")
        self.assertEqual(A.fib_label(1.63), "1.618")
        self.assertEqual(A.fib_label(0.381), "0.382")
        self.assertEqual(A.fib_label(1.0), "1.000")

    def test_label_keeps_real_ratio_when_far_from_levels(self):
        self.assertEqual(A.fib_label(0.55), "0.550")

    def test_impulse_ratios(self):
        fib = A.elliott5_fib(UP5)
        by = {f["wave"]: f for f in fib}
        self.assertAlmostEqual(by[2]["ratio"], 0.5, places=4)
        self.assertEqual(by[2]["label"], "0.500")
        self.assertAlmostEqual(by[3]["ratio"], 1.618, places=3)
        self.assertEqual(by[3]["label"], "1.618")
        self.assertAlmostEqual(by[4]["ratio"], 0.382, places=3)
        self.assertEqual(by[4]["label"], "0.382")
        self.assertAlmostEqual(by[5]["ratio"], 1.0, places=4)
        self.assertEqual(by[5]["label"], "1.000")
        self.assertEqual(by[3]["text"], "③ 1.618")

    def test_ratios_survive_a_dropped_second_wave(self):
        # 2파가 0점까지 밀린 모양 — 길이 0 나눗셈 없이 숫자가 나와야 한다
        fib = A.elliott5_fib([100.0, 100.0, 100.0, 140.0, 120.0, 160.0])
        self.assertTrue(all(f["ratio"] is None for f in fib[:1]))

    def test_correction_ratios(self):
        r = A.elliott3_check([100.0, 140.0, 116.72, 165.0])
        self.assertTrue(r["ready"])
        self.assertTrue(r["ok"], r["violations"])
        by = {f["wave"]: f for f in r["fib"]}
        self.assertAlmostEqual(by["B"]["ratio"], 0.5818, places=3)
        self.assertAlmostEqual(by["C"]["ratio"], 1.207, places=3)

    def test_correction_b_break_is_a_violation(self):
        r = A.elliott3_check([100.0, 140.0, 95.0, 160.0])
        self.assertFalse(r["ok"])
        self.assertEqual([v["rule"] for v in r["violations"]], ["b_break"])

    def test_correction_needs_four_points(self):
        self.assertFalse(A.elliott3_check([100.0, 140.0, 120.0])["ready"])


class CandidateTest(unittest.TestCase):
    def _pivots(self, vals, kinds="LHLHLH"):
        return [{"i": i * 3, "p": v, "k": kinds[i % len(kinds)]} for i, v in enumerate(vals)]

    def test_finds_the_valid_impulse(self):
        cands = A.elliott5_candidates(self._pivots(UP5))
        self.assertTrue(cands)
        self.assertEqual([round(v, 2) for v in cands[0]["vals"]], [round(v, 2) for v in UP5])
        self.assertTrue(cands[0]["check"]["ok"])

    def test_skips_a_violating_window(self):
        self.assertEqual(A.elliott5_candidates(self._pivots([100.0, 140.0, 99.0, 184.72, 160.0, 200.0])), [])

    def test_prefers_the_recent_window(self):
        piv = self._pivots(UP5)                      # 최근 구간이 유효
        old = [{"i": 100 + i, "p": 10.0 * (i + 1), "k": "L" if i % 2 == 0 else "H"} for i in range(6)]
        cands = A.elliott5_candidates(old + piv)
        self.assertTrue(cands)
        self.assertAlmostEqual(cands[0]["vals"][0], 100.0, places=3)

    def test_finds_the_correction(self):
        cands = A.elliott3_candidates(self._pivots([100.0, 140.0, 116.72, 165.0], "LHLH"))
        self.assertTrue(cands)
        self.assertTrue(cands[0]["check"]["ok"])


class SceneTest(unittest.TestCase):
    """_elliott_scene — 캔들 조회만 갈아 끼우고 나머지는 실제 코드로 돈다."""

    def setUp(self):
        self._orig = A._analysis_candles

    def tearDown(self):
        A._analysis_candles = self._orig

    def _patch(self, closes):
        rows = _rows(closes)
        A._analysis_candles = lambda market, tf, count: rows
        return rows

    def test_builds_an_impulse_action_with_invalidation(self):
        self._patch(_series([(100.0, 5), (140.0, 7), (120.0, 7), (184.72, 9), (160.0, 7), (200.0, 9)]))
        scene, why = A._elliott_scene("BTCUSDT", "1h", "ko")
        self.assertIsNone(why)
        self.assertIsNotNone(scene)
        self.assertEqual(scene["kind"], "impulse")
        self.assertEqual(scene["dir"], "up")
        self.assertEqual(len(scene["points"]), 6)
        self.assertAlmostEqual(scene["points"][0]["p"], 100.0, places=2)
        self.assertAlmostEqual(scene["points"][-1]["p"], 200.0, places=2)
        self.assertAlmostEqual(scene["invalidate"], 100.0, places=2)
        self.assertIn("참고", scene["label"])
        for p in scene["points"]:
            self.assertGreater(p["t"], 0)
        acts, note = A._elliott_actions(scene, "ko")
        self.assertIsNone(note)
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["type"], "elliott5")
        self.assertEqual(len(acts[0]["points"]), 6)

    def test_answer_states_reference_scenario_and_invalidation(self):
        self._patch(_series([(100.0, 5), (140.0, 7), (120.0, 7), (184.72, 9), (160.0, 7), (200.0, 9)]))
        scene, _ = A._elliott_scene("BTCUSDT", "1h", "ko")
        text = A.elliott_answer(scene, "ko")
        self.assertIn("참고용 시나리오", text)
        self.assertIn("무효화", text)
        self.assertIn("100", text)
        for banned in ("매수하세요", "매도하세요", "지금 사", "지금 팔"):
            self.assertNotIn(banned, text)

    def test_answer_in_each_language(self):
        self._patch(_series([(100.0, 5), (140.0, 7), (120.0, 7), (184.72, 9), (160.0, 7), (200.0, 9)]))
        scene, _ = A._elliott_scene("BTCUSDT", "1h", "en")
        self.assertIn("Reference scenario", A.elliott_answer(scene, "en"))
        scene_ja, _ = A._elliott_scene("BTCUSDT", "1h", "ja")
        self.assertIn("参考シナリオ", A.elliott_answer(scene_ja, "ja"))

    def test_no_candidate_returns_a_reason(self):
        self._patch(_series([(100.0, 60)]))
        scene, why = A._elliott_scene("BTCUSDT", "1h", "ko")
        self.assertIsNone(scene)
        self.assertTrue(why)

    def test_too_few_candles_returns_a_reason(self):
        self._patch(_series([(100.0, 10)]))
        scene, why = A._elliott_scene("BTCUSDT", "1h", "ko")
        self.assertIsNone(scene)
        self.assertIn("봉", why)


class ScenarioTest(unittest.TestCase):
    """주 시나리오(Main) + 대체 시나리오(Alt) 두 개를 함께 고르는지.

    캔들 조회만 갈아 끼우고 나머지는 실제 코드로 돈다. 아래 계열은 상승 임펄스 하나와
    그 뒤를 잇는 하락 임펄스 하나가 함께 남는 모양이라, 두 시나리오가 모두 나와야 한다.
    """

    TWO_WAYS = [(100.0, 5), (140.0, 7), (120.0, 7), (184.72, 9), (160.0, 7), (200.0, 9),
                (160.0, 9), (180.0, 7), (115.28, 9), (140.0, 7), (100.0, 9)]

    def setUp(self):
        self._orig = A._analysis_candles

    def tearDown(self):
        A._analysis_candles = self._orig

    def _patch(self, steps):
        A._analysis_candles = lambda market, tf, count: _rows(_series(steps))

    def _scenes(self, steps=None, lang="ko"):
        self._patch(steps or self.TWO_WAYS)
        scenes, why = A._elliott_scenes("BTCUSDT", "1h", lang)
        self.assertIsNone(why)
        self.assertTrue(scenes)
        return scenes

    def test_picks_main_and_alt(self):
        scenes = self._scenes()
        self.assertEqual(len(scenes), 2, "주 시나리오와 대체 시나리오 두 개가 나와야 한다")
        self.assertEqual([s["scenario"] for s in scenes], ["main", "alt"])

    def test_alt_is_a_different_scenario(self):
        main, alt = self._scenes()
        self.assertNotEqual([p["p"] for p in main["points"]], [p["p"] for p in alt["points"]])
        self.assertNotEqual([p["t"] for p in main["points"]], [p["t"] for p in alt["points"]])
        # 방향이 반대이거나 파동 유형이 달라야 '다른 관점'의 대체 시나리오다
        self.assertTrue(main["dir"] != alt["dir"] or main["kind"] != alt["kind"],
                        (main["dir"], main["kind"], alt["dir"], alt["kind"]))
        # 시작점과 끝점이 모두 겹치면 같은 셈을 두 번 그린 것이다
        self.assertFalse(main["points"][0]["t"] == alt["points"][0]["t"] and
                         main["points"][-1]["t"] == alt["points"][-1]["t"])

    def test_both_scenarios_pass_the_rules(self):
        for s in self._scenes():
            self.assertTrue(s["violations"] == [] or s["violations"] is None)
            if s["kind"] == "impulse":
                chk = A.elliott5_check([p["p"] for p in s["points"]])
            else:
                chk = A.elliott3_check([p["p"] for p in s["points"]])
            self.assertTrue(chk["ok"], (s["scenario"], chk["violations"]))
            self.assertGreater(s["invalidate"], 0)

    def test_actions_carry_scenario_and_labels(self):
        acts, note = A._elliott_actions(self._scenes(), "ko")
        self.assertIsNone(note)
        self.assertEqual(len(acts), 2)
        self.assertEqual([a["scenario"] for a in acts], ["main", "alt"])
        self.assertIn("주 시나리오", acts[0]["label"])
        self.assertIn("대체 시나리오", acts[1]["label"])
        for a in acts:
            self.assertIn(a["type"], ("elliott5", "elliott3"))
            self.assertTrue(4 <= len(a["points"]) <= 6)
            self.assertTrue(a.get("tag"))

    def test_answer_has_both_scenarios_and_both_invalidation_prices(self):
        scenes = self._scenes()
        text = A.elliott_answer(scenes, "ko")
        self.assertIn("🌊 주 시나리오(Main)", text)
        self.assertIn("🔄 대체 시나리오(Alt)", text)
        for s in scenes:
            self.assertIn(A._fmt_price(s["invalidate"], s["market"]), text)
        self.assertIn("전환", text)
        self.assertIn("참고용 시나리오", text)
        for banned in ("매수하세요", "매도하세요", "지금 사", "지금 팔"):
            self.assertNotIn(banned, text)

    def test_answer_names_both_scenarios_in_each_language(self):
        en = A.elliott_answer(self._scenes(lang="en"), "en")
        self.assertIn("Main scenario", en)
        self.assertIn("Alternate scenario", en)
        self.assertIn("Reference scenario", en)
        self.assertIn("switch to the alternate scenario", en)
        ja = A.elliott_answer(self._scenes(lang="ja"), "ja")
        self.assertIn("メインシナリオ", ja)
        self.assertIn("代替シナリオ", ja)
        self.assertIn("参考シナリオ", ja)

    def test_single_scene_keeps_the_old_call_path(self):
        # 예전 호출부·화면은 장면 하나(dict)를 그대로 넘긴다 — 그대로 동작해야 한다
        self._patch(self.TWO_WAYS)
        scene, why = A._elliott_scene("BTCUSDT", "1h", "ko")
        self.assertIsNone(why)
        self.assertEqual(scene["scenario"], "main")
        acts, note = A._elliott_actions(scene, "ko")
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["scenario"], "main")
        text = A.elliott_answer(scene, "ko")
        self.assertIn("주 시나리오", text)
        self.assertIn("무효화", text)

    def test_answer_without_alt_says_so(self):
        scene = self._scenes()[0]
        text = A.elliott_answer([scene], "ko")
        self.assertIn("주 시나리오", text)
        self.assertIn("대체 시나리오는", text)

    def test_alt_pick_skips_the_same_window(self):
        # 유효 후보가 하나뿐이면(조정 4점만 있는 스윙) 대체 시나리오를 지어내지 않는다
        piv = [{"i": 0, "p": 100.0, "k": "L"}, {"i": 3, "p": 140.0, "k": "H"},
               {"i": 6, "p": 116.72, "k": "L"}, {"i": 9, "p": 165.0, "k": "H"}]
        cands = A.elliott3_candidates(piv)
        self.assertTrue(cands)
        kind, cand = A.elliott_alt_pick(piv, "corrective", cands[0])
        self.assertIsNone(cand)
        self.assertIsNone(kind)


class IntentTest(unittest.TestCase):
    def test_elliott_words_are_recognised(self):
        for msg in ("엘리어트 파동 좀 그려줘",
                    "엘리어트 관점으로 작도해 줘",
                    "차트에 엘리엇 파동 표시해줘",
                    "draw the elliott wave count on the chart",
                    "エリオット波動を描いて",
                    "지금 파동 셈 보여줘"):
            self.assertEqual(A._draw_intent(msg, {}), "elliott", msg)

    def test_front_draw_parameter_wins(self):
        self.assertEqual(A._draw_intent("아무 말", {"draw": "elliott"}), "elliott")

    def test_other_draw_intents_still_work(self):
        self.assertEqual(A._draw_intent("지지·저항 그려줘", {}), "levels")
        self.assertEqual(A._draw_intent("손익비 그려줘", {}), "rr")
        self.assertIsNone(A._draw_intent("지금 시세 어때?", {}))

    def test_actions_for_elliott_kind(self):
        self._orig = A._analysis_candles
        try:
            A._analysis_candles = lambda market, tf, count: _rows(
                _series([(100.0, 5), (140.0, 7), (120.0, 7), (184.72, 9), (160.0, 7), (200.0, 9)]))
            scene, why = A._elliott_scene("BTCUSDT", "1h", "ko")
            acts, note = A._ai_actions("elliott", None, "BTCUSDT", "1h", "ko", scene, why)
            self.assertEqual(len(acts), 1)
            self.assertIsNone(note)
        finally:
            A._analysis_candles = self._orig

    def test_actions_without_scene_gives_a_note(self):
        acts, note = A._ai_actions("elliott", None, "BTCUSDT", "1h", "ko", None, "파동 후보 없음")
        self.assertEqual(acts, [])
        self.assertEqual(note, "파동 후보 없음")


HANGUL = re.compile("[\uac00-\ud7a3]")


class ElliottEndpointTest(unittest.TestCase):
    """/api/elliott — 더보기 › 🌊 엘리어트 파동 ①② 가 부르는 빠른 자동 분석.

    제미나이를 부르지 않고 캔들만으로 주/대체 시나리오를 계산해 바로 돌려준다.
    """

    TWO_WAYS = ScenarioTest.TWO_WAYS

    def setUp(self):
        self._orig = A._analysis_candles
        self._gem = A._gemini_answer
        A._gemini_answer = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Gemini must not be called"))

    def tearDown(self):
        A._analysis_candles = self._orig
        A._gemini_answer = self._gem

    def _patch(self, steps):
        A._analysis_candles = lambda market, tf, count: _rows(_series(steps))

    def test_returns_main_and_alt_actions(self):
        self._patch(self.TWO_WAYS)
        res = A.app.test_client().get("/api/elliott?market=BTCUSDT&tf=1h&lang=ko")
        self.assertEqual(res.status_code, 200)
        j = res.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual([a["scenario"] for a in j["actions"]], ["main", "alt"])
        self.assertIn("주 시나리오", j["answer"])
        self.assertEqual(j["note"], "")
        self.assertNotIn("gemini", j)

    def test_each_language_gets_its_own_answer(self):
        self._patch(self.TWO_WAYS)
        c = A.app.test_client()
        for lang, word in (("en", "Main scenario"), ("ja", "メインシナリオ"),
                           ("tw", "主要情境"), ("es", "Escenario principal")):
            j = c.get("/api/elliott?market=BTCUSDT&tf=1h&lang=" + lang).get_json()
            self.assertIn(word, j["answer"], lang)
            self.assertIsNone(HANGUL.search(j["answer"]), "%s 답변에 한글이 섞였다: %s" % (lang, j["answer"][:120]))

    def test_no_candidate_returns_a_note_not_actions(self):
        self._patch([(100.0, 60)])
        c = A.app.test_client()
        j = c.get("/api/elliott?market=BTCUSDT&tf=1h&lang=ko").get_json()
        self.assertTrue(j["ok"])
        self.assertNotIn("actions", j)
        self.assertTrue(j["note"])
        self.assertEqual(j["answer"], "")
        for lang in ("en", "ja", "tw", "es"):
            jl = c.get("/api/elliott?market=BTCUSDT&tf=1h&lang=" + lang).get_json()
            self.assertTrue(jl["note"], lang)
            self.assertIsNone(HANGUL.search(jl["note"]), lang)

    def test_too_few_candles_returns_a_localized_note(self):
        self._patch([(100.0, 10)])
        c = A.app.test_client()
        for lang in ("en", "ja", "tw", "es"):
            jl = c.get("/api/elliott?market=BTCUSDT&tf=1h&lang=" + lang).get_json()
            self.assertTrue(jl["note"], lang)
            self.assertIsNone(HANGUL.search(jl["note"]), lang)

    def test_bad_market_is_rejected(self):
        res = A.app.test_client().get("/api/elliott?market=not%20a%20market!!&tf=1h")
        self.assertEqual(res.status_code, 400)

    def test_bad_tf_falls_back_to_15m(self):
        self._patch(self.TWO_WAYS)
        j = A.app.test_client().get("/api/elliott?market=BTCUSDT&tf=99x&lang=ko").get_json()
        self.assertEqual(j["tf"], "15m")

    def test_ai_chat_no_candidate_note_has_tw(self):
        acts, note = A._ai_actions("elliott", None, "BTCUSDT", "1h", "tw", None, None)
        self.assertEqual(acts, [])
        self.assertTrue(note)
        self.assertIsNone(HANGUL.search(note), note)


if __name__ == "__main__":
    unittest.main()
