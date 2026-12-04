import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.catalog import match_catalog


class CatalogMatchTest(unittest.TestCase):
    def test_air_transport(self):
        r = match_catalog("本公司主要从事国际、国内（含港澳）航空客货邮运输业务；与航空运输相关的服务业务")
        self.assertTrue(r["matched"])
        self.assertEqual(r["item_text"], "航空运输")

    def test_shipping_port(self):
        r = match_catalog("公司主营业务为船舶运输和轮渡港口服务，主要经营琼州海峡客滚运输相关航线")
        self.assertTrue(r["matched"])
        self.assertEqual(r["item_id"], 70)

    def test_rubber(self):
        r = match_catalog("本公司属于天然橡胶行业。主要经营活动为天然橡胶生产、种植、加工、销售")
        self.assertTrue(r["matched"])
        self.assertEqual(r["item_id"], 8)
        self.assertIn("热带经济林", r["item_text"])

    def test_road_passenger(self):
        r = match_catalog("本公司属于道路运输行业，主要产品和服务为道路客运、客运站场开发经营")
        self.assertTrue(r["matched"])
        self.assertEqual(r["item_id"], 65)

    def test_unknown(self):
        r = match_catalog("一家做区块链咨询和咖啡贸易的公司")
        self.assertFalse(r["matched"])


if __name__ == "__main__":
    unittest.main()
