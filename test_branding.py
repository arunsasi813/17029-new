import struct, unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import branding, coord_ops


class BrandingTest(unittest.TestCase):
    def page(self):
        return coord_ops.inject(Path(__file__).with_name('index.html').read_text(encoding='utf-8'))

    def test_logo_added_once_with_embedded_images_allowed(self):
        html = branding.apply(self.page())
        self.assertEqual(html.count('class="app-logo"'), 1)
        self.assertIn('<div class="identity"><img class="app-logo" src="data:image/png;base64,', html)
        self.assertIn("default-src 'none'; img-src data:;", html)
        self.assertIn('connect-src \'none\'', html)  # nothing else is loosened
        self.assertLess(html.index('id="branding"'), html.index('</head>'))
        self.assertEqual(branding.apply(html), html)

    def test_missing_logo_leaves_page_unchanged(self):
        with TemporaryDirectory() as tmp:
            page = self.page()
            self.assertEqual(branding.apply(page, Path(tmp) / 'none.png'), page)

    def test_icon_has_windows_sizes(self):
        raw = branding.ICON.read_bytes()
        reserved, kind, count = struct.unpack_from('<HHH', raw)
        self.assertEqual((reserved, kind), (0, 1))
        sizes = {(raw[6 + 16 * i] or 256, raw[7 + 16 * i] or 256) for i in range(count)}
        self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= sizes)
        png = branding.LOGO.read_bytes()
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        width, height, depth, colour = struct.unpack_from('>IIBB', png, 16)
        self.assertEqual((width, height, depth, colour), (128, 128, 8, 6))  # 8-bit RGBA


if __name__ == '__main__':
    unittest.main()
