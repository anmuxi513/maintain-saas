# -*- coding: utf-8 -*-
"""fast_quality 质量门槛单测（python -m unittest 运行）"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import fast_quality as fq


class TestValidateDisposal(unittest.TestCase):
    def test_residual_word_rejected(self):
        # 红线用例：不得放行"水泥"这类孤词
        ok, reason = fq.validate_disposal("水泥", query="水泥路面板底脱空灌浆怎么处理？")
        self.assertFalse(ok)
        self.assertIn("残词", reason)

    def test_short_non_allow_rejected(self):
        ok, _ = fq.validate_disposal("灌浆")
        self.assertFalse(ok)

    def test_short_allow_passed(self):
        ok, _ = fq.validate_disposal("开槽灌缝")
        self.assertTrue(ok)
        ok2, _ = fq.validate_disposal("板底压浆")
        self.assertTrue(ok2)

    def test_normal_disposal_passed(self):
        ok, _ = fq.validate_disposal("开槽灌缝+薄层罩面")
        self.assertTrue(ok)
        ok2, _ = fq.validate_disposal("铣刨重铺")
        self.assertTrue(ok2)

    def test_incomplete_tail_rejected(self):
        ok, _ = fq.validate_disposal("水泥浆、粉煤灰水泥浆")
        self.assertFalse(ok)

    def test_guide_word_prefix_rejected(self):
        ok, _ = fq.validate_disposal("宜采用冷再生")
        self.assertFalse(ok)

    def test_disease_mismatch_rejected(self):
        case = "沥青路面龟裂(中)，面积85m²，处置方式：开槽灌缝+薄层罩面，单价22元/m²"
        ok, _ = fq.validate_disposal("局部换板", query="水泥路面坑槽，面积约40平方米", source="tenant", case_text=case)
        self.assertFalse(ok)

    def test_disease_match_passed(self):
        case = "水泥路面坑槽(中)，面积35m²，处置方式：局部换板，单价180元/m²"
        ok, _ = fq.validate_disposal("局部换板", query="水泥路面坑槽，面积约40平方米", source="tenant", case_text=case)
        self.assertTrue(ok)


class TestComplexity(unittest.TestCase):
    def test_low_when_disease_and_area(self):
        self.assertEqual(fq.complexity("沥青路面龟裂，面积约85平方米，费用？"), "low")
        self.assertEqual(fq.complexity("水泥路面坑槽，面积约40平方米，怎么处理？"), "low")

    def test_high_when_deep_signal(self):
        self.assertEqual(fq.complexity("坑槽处置的施工流程和步骤是什么？"), "high")

    def test_high_when_non_pavement(self):
        self.assertEqual(fq.complexity("路基边坡垮塌怎么处治？"), "high")

    def test_high_when_multi_disease(self):
        self.assertEqual(fq.complexity("沥青路面坑槽加沉陷，面积约200平方米，怎么处理？"), "high")

    def test_mid_when_disease_only(self):
        self.assertEqual(fq.complexity("水泥路面板底脱空灌浆怎么处理？"), "mid")


class TestValidateLlmShort(unittest.TestCase):
    def test_ok_short(self):
        ok, cleaned = fq.validate_llm_short("板底压浆处治，采用水泥基浆液灌注")
        self.assertTrue(ok)
        self.assertIn("板底压浆", cleaned)

    def test_evasive_rejected(self):
        ok, _ = fq.validate_llm_short("无法确定，建议咨询专业人员")
        self.assertFalse(ok)

    def test_too_long_rejected(self):
        ok, _ = fq.validate_llm_short("这是一个特别长的句子" * 10)
        self.assertFalse(ok)

    def test_empty_rejected(self):
        ok, _ = fq.validate_llm_short("")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
