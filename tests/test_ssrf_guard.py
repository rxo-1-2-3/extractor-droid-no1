"""任意URL取得のSSRF対策（_is_public_ip）を固定する。

実運用で踏んだ不具合: IPv6のみの網やDNS64環境では、公開サイトのアドレスが
NAT64の 64:ff9b::/96 で返る。Python の ipaddress はこの範囲を
is_reserved=True と判定するため、素直に弾くと公開サイトにすら繋がらない。
（quote.jpx.co.jp が 64:ff9b::1241:9405 で返り、JPX株価情報が全件失敗した）

かといって範囲を素通しにすると 64:ff9b::7f00:1 で 127.0.0.1 に届いてしまう。
埋め込まれたIPv4を取り出して、そのIPv4で判定するのが正しい。
「通すべきものが通る」と「通してはいけないものが通らない」を両方固定する。
"""

import unittest

from core.bulk import _embedded_ipv4, _is_public_ip


class TestAllowed(unittest.TestCase):
    """公開サイトへは繋げること。"""

    def test_plain_ipv4(self):
        self.assertTrue(_is_public_ip("18.65.148.5"))

    def test_nat64_of_public_ipv4(self):
        """18.65.148.5 の NAT64 表現。同じ宛先なので同じ判定になること。"""
        self.assertTrue(_is_public_ip("64:ff9b::1241:9405"))

    def test_ipv4_mapped_public(self):
        self.assertTrue(_is_public_ip("::ffff:18.65.148.5"))

    def test_plain_global_ipv6(self):
        self.assertTrue(_is_public_ip("2001:4860:4860::8888"))


class TestBlocked(unittest.TestCase):
    """内部宛は拒否すること。IPv6に包んで迂回できないこと。"""

    def test_loopback_and_private_ipv4(self):
        for ip in ("127.0.0.1", "10.0.0.1", "192.168.0.1", "172.16.0.1",
                   "169.254.169.254", "0.0.0.0"):
            self.assertFalse(_is_public_ip(ip), ip)

    def test_nat64_cannot_smuggle_internal(self):
        """64:ff9b:: に内部アドレスを包んでも通さない。範囲の素通しは危ない。"""
        for ip, why in (("64:ff9b::7f00:1", "127.0.0.1"),
                        ("64:ff9b::a00:1", "10.0.0.1"),
                        ("64:ff9b::c0a8:1", "192.168.0.1"),
                        ("64:ff9b::ac10:1", "172.16.0.1"),
                        ("64:ff9b::a9fe:a9fe", "169.254.169.254（メタデータ）")):
            self.assertFalse(_is_public_ip(ip), f"{ip} = {why}")

    def test_ipv4_mapped_cannot_smuggle_internal(self):
        for ip in ("::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254"):
            self.assertFalse(_is_public_ip(ip), ip)

    def test_sixtofour_cannot_smuggle_internal(self):
        """6to4(2002::/16) に内部アドレスを包んでも通さない。"""
        self.assertFalse(_is_public_ip("2002:7f00:1::"))
        self.assertFalse(_is_public_ip("2002:a00:1::"))

    def test_internal_ipv6(self):
        for ip in ("::1", "::", "fd00::1", "fe80::1", "ff02::1"):
            self.assertFalse(_is_public_ip(ip), ip)

    def test_garbage(self):
        for ip in ("", "not-an-ip", "999.999.999.999", "localhost"):
            self.assertFalse(_is_public_ip(ip), ip)


class TestEmbeddedIPv4(unittest.TestCase):
    """埋め込みIPv4の取り出し。"""

    def _emb(self, ip):
        import ipaddress
        return _embedded_ipv4(ipaddress.ip_address(ip))

    def test_nat64(self):
        self.assertEqual(str(self._emb("64:ff9b::1241:9405")), "18.65.148.5")

    def test_ipv4_mapped(self):
        self.assertEqual(str(self._emb("::ffff:18.65.148.5")), "18.65.148.5")

    def test_local_use_prefix_is_not_the_well_known_one(self):
        """64:ff9b:1::/48 は別物（RFC 8215の local-use）。既定プレフィックス扱いしない。"""
        self.assertIsNone(self._emb("64:ff9b:1::1241:9405"))

    def test_other_ipv6_has_none(self):
        self.assertIsNone(self._emb("2001:4860:4860::8888"))

    def test_ipv4_has_none(self):
        self.assertIsNone(self._emb("18.65.148.5"))


if __name__ == "__main__":
    unittest.main()
