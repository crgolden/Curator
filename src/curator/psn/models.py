from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final

BRONZE_KEY: Final = "bronze"
SILVER_KEY: Final = "silver"
GOLD_KEY: Final = "gold"
PLATINUM_KEY: Final = "platinum"

ALL_TROPHY_GROUPS: Final = "all"
DEFAULT_TROPHY_TITLE_LIMIT: Final = 100
DEFAULT_TITLE_STATS_LIMIT: Final = 200


@dataclass(frozen=True, slots=True)
class TrophyCounts:
    bronze: int = 0
    silver: int = 0
    gold: int = 0
    platinum: int = 0

    @property
    def total(self) -> int:
        return self.bronze + self.silver + self.gold + self.platinum


@dataclass(frozen=True, slots=True)
class TrophySummary:
    level: int
    progress: int
    tier: int
    earned: TrophyCounts
    account_id: str | None = None


@dataclass(frozen=True, slots=True)
class TrophyTitle:
    name: str | None
    np_communication_id: str | None
    platforms: tuple[str, ...]
    progress: int | None
    earned: TrophyCounts
    defined: TrophyCounts
    last_updated: str | None = None


@dataclass(frozen=True, slots=True)
class Presence:
    online_status: str | None = None
    platform: str | None = None
    last_online_date: str | None = None
    game_title: str | None = None


@dataclass(frozen=True, slots=True)
class TrophyDetail:
    trophy_id: int | None
    name: str | None
    detail: str | None
    type: str | None = None
    hidden: bool | None = None
    icon_url: str | None = None
    earned: bool | None = None
    earned_date: str | None = None
    progress_rate: int | None = None
    rarity: float | None = None


@dataclass(frozen=True, slots=True)
class TrophyGroup:
    group_id: str | None
    name: str | None
    detail: str | None = None
    icon_url: str | None = None
    progress: int | None = None
    defined: TrophyCounts = field(default_factory=TrophyCounts)
    earned: TrophyCounts = field(default_factory=TrophyCounts)
    last_updated: str | None = None


@dataclass(frozen=True, slots=True)
class TrophyGroups:
    title_name: str | None
    platforms: tuple[str, ...]
    progress: int | None
    defined: TrophyCounts
    earned: TrophyCounts
    groups: tuple[TrophyGroup, ...]
    last_updated: str | None = None


@dataclass(frozen=True, slots=True)
class TitleStat:
    title_id: str | None
    name: str | None
    category: str | None = None
    play_count: int | None = None
    first_played: str | None = None
    last_played: str | None = None
    play_duration_seconds: int | None = None
    image_url: str | None = None


@dataclass(frozen=True, slots=True)
class TitleConcept:
    concept_id: str | None
    name: str | None = None
    type: str | None = None
    publisher: str | None = None
    release_date: date | None = None
    minimum_age: int | None = None
    content_rating: str | None = None
    rating_authority: str | None = None
    star_rating: float | None = None
    genres: tuple[str, ...] = ()
    title_ids: tuple[str, ...] = ()
    cover_image_url: str | None = None
    multiplayer: bool | None = None


@dataclass(frozen=True, slots=True)
class Entitlement:
    entitlement_id: str | None
    name: str | None = None
    title_id: str | None = None
    concept_id: str | None = None
    product_id: str | None = None
    sku_id: str | None = None
    package_type: str | None = None
    game_type: str | None = None
    active: bool | None = None
    active_date: str | None = None
    image_url: str | None = None
    title_image_url: str | None = None
    game_icon_url: str | None = None
    concept_icon_url: str | None = None
    is_game: bool | None = None
    platform_ids: tuple[str, ...] = ()
    game_meta_name: str | None = None
    concept_meta_name: str | None = None
    title_meta_name: str | None = None


@dataclass(frozen=True, slots=True)
class ProfileShareLink:
    share_url: str | None = None
    share_image_url: str | None = None
    share_image_url_destination: str | None = None


@dataclass(frozen=True, slots=True)
class AccountDevice:
    device_id: str | None
    device_type: str | None = None
    device_name: str | None = None
    activation_type: str | None = None
    activation_date: str | None = None
    deactivation_date: str | None = None


@dataclass(frozen=True, slots=True)
class AccountEmail:
    address: str | None = None
    is_main: bool = False
    is_verified: bool = False
    qualifier: str | None = None


@dataclass(frozen=True, slots=True)
class AccountPhone:
    number: str | None = None
    country_code: str | None = None
    is_main: bool = False
    is_verified: bool = False
    qualifier: str | None = None


@dataclass(frozen=True, slots=True)
class AccountAddress:
    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    subdivision: str | None = None
    postal_code: str | None = None
    country: str | None = None
    is_main: bool = False
    qualifier: str | None = None


@dataclass(frozen=True, slots=True)
class AccountDetails:
    account_id: str | None = None
    online_id: str | None = None
    account_uuid: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    primary_email: str | None = None
    emails: tuple[AccountEmail, ...] = ()
    phones: tuple[AccountPhone, ...] = ()
    addresses: tuple[AccountAddress, ...] = ()
    date_of_birth: str | None = None
    language: str | None = None
    region: str | None = None
    legal_country: str | None = None
    is_banned: bool = False
    is_suspended: bool = False
    np_status: str | None = None
    customer_since: str | None = None
    has_pin: bool = False
    verification_status: str | None = None
    adult_verification_status: str | None = None
    last_update_date: str | None = None


@dataclass(frozen=True, slots=True)
class PersonalDetail:
    first_name: str | None = None
    middle_name: str | None = None
    last_name: str | None = None
    profile_picture_urls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Profile:
    about_me: str | None = None
    avatars: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    is_officially_verified: bool = False
    personal_detail: PersonalDetail | None = None


@dataclass(frozen=True, slots=True)
class SocialUser:
    account_id: str
    online_id: str | None = None


@dataclass(frozen=True, slots=True)
class Friendship:
    relation: str | None = None
    personal_detail_sharing: str | None = None
    friends_count: int | None = None
    mutual_friends_count: int | None = None


@dataclass(frozen=True, slots=True)
class ChatGroup:
    group_id: str | None
    name: str | None = None
    favorite: bool | None = None
    member_count: int = 0
    members: tuple[SocialUser, ...] = ()
    modified_at: str | None = None


@dataclass(frozen=True, slots=True)
class SentMessage:
    message_uid: str | None
    created_at: str | None = None


@dataclass(frozen=True, slots=True)
class ChatMessage:
    message_uid: str | None
    body: str | None = None
    message_type: int | None = None
    created_at: str | None = None
    sender: SocialUser | None = None


@dataclass(frozen=True, slots=True)
class LibraryGame:
    title_id: str | None
    name: str | None = None
    platform: str | None = None
    concept_id: str | None = None
    product_id: str | None = None
    image_url: str | None = None
    last_played: str | None = None
    is_active: bool | None = None


@dataclass(frozen=True, slots=True)
class GameSearchResult:
    id: str | None
    kind: str | None = None
    default_product_id: str | None = None
    name: str | None = None
    platforms: tuple[str, ...] = ()
    cover_image_url: str | None = None
    classification: str | None = None
    price: str | None = None
    discounted_price: str | None = None
    is_free: bool | None = None


@dataclass(frozen=True, slots=True)
class PlayerSearchResult:
    account_id: str | None
    online_id: str | None = None
    avatar_url: str | None = None
    is_ps_plus: bool | None = None
    relationship: str | None = None


def trophy_counts(source: dict[str, Any] | None) -> TrophyCounts:
    if source is None:
        return TrophyCounts()
    return TrophyCounts(
        int(source.get(BRONZE_KEY, 0) or 0),
        int(source.get(SILVER_KEY, 0) or 0),
        int(source.get(GOLD_KEY, 0) or 0),
        int(source.get(PLATINUM_KEY, 0) or 0),
    )
