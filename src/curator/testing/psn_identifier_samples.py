from __future__ import annotations

from typing import Final

from curator.testing.generated import lowercase_token

EMPTY: Final = lowercase_token(0)
NON_ASCII_DIGIT: Final = "\N{ARABIC-INDIC DIGIT ONE}"
ENCODED_TRAVERSALS: Final = ("%2e%2e/%2e%2e", "a%2F..%2Fb", "a\\..\\b")
TRAVERSALS: Final = ("..", "../..", "%2e%2e", "%2E%2E%2F", "a/../b", "a%2f..%2fb", "a\\..\\b")

ACCOUNT_IDS: Final = ("0", "1234567890123456789", "82140198221703437840")
NOT_ACCOUNT_IDS: Final = (EMPTY, "12a", "-1", "1.2", "821401982217034378401", NON_ASCII_DIGIT, *TRAVERSALS)
ONLINE_IDS: Final = ("deeprog", "Abc", "a_b-c", "SixteenCharsLong")
NOT_ONLINE_IDS: Final = ("ab", "SeventeenCharsXYZ", "has space", "has.dot", *TRAVERSALS)
NP_COMMUNICATION_IDS: Final = ("NPWR15509_00", "NPWR00845_00", "NPWR1234567_99")
NOT_NP_COMMUNICATION_IDS: Final = (
    EMPTY,
    "NPWR_00",
    "npwr15509_00",
    "NPWR15509",
    f"NPWR15509_{NON_ASCII_DIGIT}{NON_ASCII_DIGIT}",
    *TRAVERSALS,
)
TROPHY_GROUPS: Final = ("1", "001", "all")
NOT_TROPHY_GROUPS: Final = (EMPTY, "a-b", "a_b", *TRAVERSALS)
NOT_GROUP_IDS: Final = (
    EMPTY,
    "new-group",
    "~300A4EB95AD46BAD",
    "~300A4EB95AD46BAD.7DEFC8FC0BA52FC",
    "ba08b67ca0b044b7688a29abdc884f37b5dd47cd",
    "ba08b67ca0b044b7688a29abdc884f37b5dd47cd-",
    f"ba08b67ca0b044b7688a29abdc884f37b5dd47cd-{NON_ASCII_DIGIT}",
    *TRAVERSALS,
)
