from __future__ import annotations

from typing import Final

from curator.psn.title_platform import ConsolePlatform

RECORDED_TITLE_IDS: Final = (
    ("PPSA01342_00", ConsolePlatform.PS5),
    ("CUSA00207_00", ConsolePlatform.PS4),
    ("BLUS30443_00", ConsolePlatform.PS3),
    ("BLES00001_00", ConsolePlatform.PS3),
    ("NPUB30696_00", ConsolePlatform.PS3),
    ("NPUA80145_00", ConsolePlatform.PS3),
    ("BCUS98148_00", ConsolePlatform.PS3),
    ("NPUO00010_00", ConsolePlatform.PS3),
    ("PCSA00134_00", ConsolePlatform.PSVITA),
    ("PCSE00972_00", ConsolePlatform.PSVITA),
    ("NPVA51210_CN", ConsolePlatform.PSVITA),
    ("NPVB03904_CN", ConsolePlatform.PSVITA),
    ("UCUS98615_00", ConsolePlatform.PSP),
    ("ULUS10041_00", ConsolePlatform.PSP),
    ("NPUG80325_00", ConsolePlatform.PSP),
)

RECORDED_NON_TITLE_IDS: Final = (
    "SUBC00002_00",
    "SCEAPROMO_00",
    "NPIA90007_01",
    "NPUP10021_00",
    "NPUK00035_00",
)
