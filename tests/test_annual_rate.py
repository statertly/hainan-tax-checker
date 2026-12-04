import unittest

from app.t003.annual import _parent_rate


class ParentRateTest(unittest.TestCase):
    def test_joint_subject_hna(self):
        text = "本公司以及本公司之子公司海航技术及吉耐斯本年度适用 15% 的企业所得税税率。"
        self.assertEqual(_parent_rate(text), 15)

    def test_subsidiary_only_excluded(self):
        text = "本公司之子公司下属服务公司本年度适用 15% 的企业所得税税率。"
        self.assertIsNone(_parent_rate(text))

    def test_subsidiary_without_zhi_excluded(self):
        text = "本公司子公司本年度适用 15% 的企业所得税税率。"
        self.assertIsNone(_parent_rate(text))

    def test_subsidiary_under_excluded(self):
        text = "本公司下属服务公司本年度适用 15% 的企业所得税税率。"
        self.assertIsNone(_parent_rate(text))

    def test_joint_and(self):
        text = "本公司及子公司本年度适用 15% 的企业所得税税率。"
        self.assertEqual(_parent_rate(text), 15)

    def test_parent_25(self):
        text = "本公司本年度适用 25% 的企业所得税税率。"
        self.assertEqual(_parent_rate(text), 25)

    def test_not_income_tax_context(self):
        self.assertIsNone(_parent_rate("本公司本年度适用 13% 的增值税税率。"))


if __name__ == "__main__":
    unittest.main()
