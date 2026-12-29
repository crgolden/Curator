from __future__ import annotations

import re
from typing import Final

ACCOUNT_ID: Final = re.compile(r"^\d{1,20}$", re.ASCII)
ONLINE_ID: Final = re.compile(r"^[A-Za-z0-9_-]{3,16}$")
NP_COMMUNICATION_ID: Final = re.compile(r"^NPWR\d{4,7}_\d{2}$", re.ASCII)
TROPHY_GROUP: Final = re.compile(r"^[A-Za-z0-9]{1,16}$")
DIRECT_MESSAGE_GROUP_ID: Final = re.compile(r"^~[0-9A-Fa-f]{16}\.[0-9A-Fa-f]{16}$")
ALLOCATED_GROUP_ID: Final = re.compile(r"^[0-9A-Fa-f]{40}-\d{1,10}$", re.ASCII)

ACCOUNT_ID_MESSAGE: Final = "Not a PSN account id."
ONLINE_ID_MESSAGE: Final = "Not a PSN online id."
NP_COMMUNICATION_ID_MESSAGE: Final = "Not a PSN npCommunicationId."
TROPHY_GROUP_MESSAGE: Final = "Not a PSN trophy group."
GROUP_ID_MESSAGE: Final = "Not a PSN chat group id."


class InvalidPsnIdentifierError(ValueError):
    pass


def validate_account_id(value: str) -> str:
    return _checked(value, ACCOUNT_ID_MESSAGE, ACCOUNT_ID)


def validate_online_id(value: str) -> str:
    return _checked(value, ONLINE_ID_MESSAGE, ONLINE_ID)


def validate_np_communication_id(value: str) -> str:
    return _checked(value, NP_COMMUNICATION_ID_MESSAGE, NP_COMMUNICATION_ID)


def validate_trophy_group(value: str) -> str:
    return _checked(value, TROPHY_GROUP_MESSAGE, TROPHY_GROUP)


def validate_group_id(value: str) -> str:
    return _checked(value, GROUP_ID_MESSAGE, DIRECT_MESSAGE_GROUP_ID, ALLOCATED_GROUP_ID)


def _checked(value: str, message: str, *shapes: re.Pattern[str]) -> str:
    if any(shape.match(value) for shape in shapes):
        return value
    raise InvalidPsnIdentifierError(message)
