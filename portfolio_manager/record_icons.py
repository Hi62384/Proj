"""Small, theme-consistent vector symbols independent of OS file associations."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Original simple line geometry, in a shared 24px view box.
SHAPES = {
    'paid-work': '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V4h8v3M3 12h18M10 12v2h4v-2"/>',
    'remote-employment': '<rect x="3" y="3" width="18" height="13" rx="2"/><path d="M8 21h8m-4-5v5"/>',
    'freelancing-and-contracts': '<path d="M5 3h10l4 4v14H5zM15 3v5h4M8 12h8m-8 4h8"/>',
    'direct-business-opportunities': '<path d="M3 20h18M4 20V9l8-6 8 6v11M9 20v-6h6v6"/>',
    'audience-and-content': '<path d="M3 9v6h4l3 6h4l-3-6 10 4V5L7 9z"/>',
    'social-media-and-video': '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z"/>',
    'virtual-creators': '<rect x="4" y="6" width="16" height="15" rx="4"/><path d="M12 6V3M8 12h1m6 0h1m-8 4h8"/>',
    'websites-and-publications': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c-6 6-6 12 0 18m0-18c6 6 6 12 0 18"/>',
    'functional-products': '<path d="m3 7 9-4 9 4v10l-9 4-9-4zM3 7l9 5 9-5M12 12v9"/>',
    'digital-products-and-assets': '<path d="M6 3h8l4 4v14H6zM14 3v5h4m-6 2v7m-3-3 3 3 3-3"/>',
    'physical-products': '<path d="M3 8h18v13H3zM2 3h20v5H2zM9 12h6"/>',
    'software-and-applications': '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m8 9-3 3 3 3m8-6 3 3-3 3m-3-7-2 8"/>',
    'creative-products': '<path d="M12 3a9 9 0 1 0 0 18h2a2 2 0 0 0 0-4h-1a2 2 0 0 1 0-4h4a4 4 0 0 0 4-4c0-3-4-6-9-6z"/><path d="M7 10h.1M10 7h.1M14 7h.1"/>',
    'games-and-interactive-entertainment': '<path d="M7 7h10c3 0 4 3 5 9 0 3-3 4-5 1l-2-2H9l-2 2c-2 3-5 2-5-1 1-6 2-9 5-9zM6 10v5m-2-2h5m7-2h.1m3 3h.1"/>',
    'books-and-stories': '<path d="M12 6C9 3 5 3 3 4v15c3-1 6-1 9 2 3-3 6-3 9-2V4c-2-1-6-1-9 2zm0 0v15"/>',
    'art-audio-and-entertainment': '<path d="M3 14v-2a9 9 0 0 1 18 0v2M3 14h5v7H3zm13 0h5v7h-5z"/>',
    'investing': '<path d="M3 3v18h18M6 16l5-6 4 3 6-8m-5 0h5v5"/>',
    'stocks-and-funds': '<path d="M6 2v4m0 7v4m6-9v4m0 6v4m6-20v4m0 8v4M4 6h4v7H4zm6 6h4v6h-4zm6-6h4v8h-4z"/>',
    'savings-and-fixed-income': '<path d="M5 8a8 8 0 0 1 12-2l2-2v5l3 3v5h-4l-1 4h-3v-3H9v3H6l-1-5a4 4 0 0 1 0-8zM8 8h5m4 3h.1"/>',
    'real-estate-and-alternative-investments': '<path d="M3 21V8l7-5v18M10 11l11-4v14M2 21h20m-7-8v2m3-3v2m-3 3v2m-8-9v2m-3 3v2"/>',
    'other-income': '<rect x="3" y="5" width="18" height="15" rx="2"/><path d="M3 9h18m-5 3h5v5h-5a2.5 2.5 0 0 1 0-5z"/>',
    'bounties-and-competitions': '<path d="M7 3h10v6a5 5 0 0 1-10 0zM7 5H3v3a4 4 0 0 0 4 4m10-7h4v3a4 4 0 0 1-4 4m-5 2v5m-5 2h10"/>',
    'rewards-and-paid-participation': '<path d="M3 8h18v4H3zm2 4v9h14v-9M12 8v13m0-13C2 8 6 0 12 8c6-8 10 0 0 0z"/>',
    'other-opportunities': '<circle cx="12" cy="12" r="9"/><path d="m8 16 3-6 5-2-3 6z"/>',
    'project': '<path d="M5 3h10l4 4v14H5zM15 3v5h4m-11 4h8m-8 4h6"/>',
    'task': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="m7 9 2 2 3-4m2 3h3m-10 6 2 2 3-4m2 3h3"/>',
    'franchise': '<rect x="8" y="2" width="8" height="6" rx="1"/><rect x="2" y="16" width="8" height="6" rx="1"/><rect x="14" y="16" width="8" height="6" rx="1"/><path d="M12 8v4H6v4m6-4h6v4"/>',
}


def record_icon(key, color='#e6c47b'):
    shape = SHAPES.get(key, SHAPES['other-opportunities'])
    source = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
              f'<g stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" '
              f'fill="none">{shape}</g></svg>')
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(source.encode('utf-8'))).render(painter)
    painter.end()
    return QIcon(pixmap)
