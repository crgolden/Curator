from __future__ import annotations

from typing import Final

ENTITLEMENT_ART_SQL: Final = """(
                           SELECT COALESCE(es.title_image_url, es.concept_icon_url, es.game_icon_url)
                           FROM entitlement_snapshots es
                           JOIN library_entries le_art ON le_art.title_id = es.title_id
                           WHERE le_art.game_id = g.game_id
                             AND COALESCE(es.title_image_url, es.concept_icon_url, es.game_icon_url) IS NOT NULL
                           ORDER BY es.last_seen_at DESC
                           LIMIT 1
                       )"""
STORE_COVER_SQL: Final = "g.store_cover_image_url"
SQUARE_COVER_ART_SQL: Final = f"COALESCE({ENTITLEMENT_ART_SQL}, {STORE_COVER_SQL})"
