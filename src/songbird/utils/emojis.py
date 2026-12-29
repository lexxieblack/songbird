import os

from discord import PartialEmoji
from dotenv import dotenv_values


def _emoji_set() -> str:
    """Return "devbird" when BOT__EMOJI_SET selects it, otherwise "songbird"."""
    value = os.environ.get("BOT__EMOJI_SET")
    if value is None:
        value = dotenv_values(".env").get("BOT__EMOJI_SET")
    return "devbird" if (value or "").strip().lower() == "devbird" else "songbird"


_DEVBIRD = _emoji_set() == "devbird"


def _emoji(name: str, *, devbird: int, songbird: int, animated: bool = False) -> PartialEmoji:
    """Build an emoji with the active bot's ID."""
    emoji_id = devbird if _DEVBIRD else songbird
    return PartialEmoji(name=name, animated=animated, id=emoji_id)


# Custom emojis
ARROW_RIGHT = _emoji("arrow_right", devbird=1506347098843648120, songbird=1586871784915865801, animated=True)
ARROW_LEFT = _emoji("arrow_left", devbird=1506347097387958373, songbird=1586871778112962670, animated=True)
BLANK_BLOCK = _emoji("blank_block", devbird=1580581725380026539, songbird=1586869665890832547)
BOT = _emoji("bot", devbird=1579100134162309260, songbird=1586869667798982748)
WARNING_ONE = _emoji("warning_1", devbird=1542967885700399196, songbird=1542967885700399196, animated=True)
WARNING_TWO = _emoji("warning_2", devbird=1542967871246696489, songbird=1542967871246696489, animated=True)

# Card emojis
CARD_A = _emoji("card_a", devbird=1580692836431429873, songbird=1586870029545377833, animated=True)
CARD_2 = _emoji("card_2", devbird=1580692811165208777, songbird=1586869988562698401, animated=True)
CARD_3 = _emoji("card_3", devbird=1580692813094330559, songbird=1586869992828174509, animated=True)
CARD_4 = _emoji("card_4", devbird=1580692815405392043, songbird=1586869997538517146, animated=True)
CARD_5 = _emoji("card_5", devbird=1580692817322188931, songbird=1586870003909529682, animated=True)
CARD_6 = _emoji("card_6", devbird=1580692819494965512, songbird=1586870008741367838, animated=True)
CARD_7 = _emoji("card_7", devbird=1580692821487255683, songbird=1586870012596068433, animated=True)
CARD_8 = _emoji("card_8", devbird=1580692824544780470, songbird=1586870017138499674, animated=True)
CARD_9 = _emoji("card_9", devbird=1580692831201267722, songbird=1586870021781463195, animated=True)
CARD_10 = _emoji("card_10", devbird=1580692834099404930, songbird=1586870025208467479, animated=True)
CARD_J = _emoji("card_j", devbird=1580692838352425031, songbird=1586870150932467732, animated=True)
CARD_Q = _emoji("card_q", devbird=1580692843415085209, songbird=1586870159493042338, animated=True)
CARD_K = _emoji("card_k", devbird=1580692840521011240, songbird=1586870154917060738, animated=True)
CARD_BACK = _emoji("card_back", devbird=1586870344566968400, songbird=1586870344566968400, animated=True)
CARD_JOKER = _emoji("card_joker", devbird=1586872894481244171, songbird=1586872710708076644, animated=True)

CARD_A_STATIC = _emoji("card_a_static", devbird=1580697201460379700, songbird=1586870027662131381)
CARD_2_STATIC = _emoji("card_2_static", devbird=1580697183458430997, songbird=1586869986834653307)
CARD_3_STATIC = _emoji("card_3_static", devbird=1580697185656512712, songbird=1586869990475305111)
CARD_4_STATIC = _emoji("card_4_static", devbird=1580697187392946437, songbird=1586869995034382471)
CARD_5_STATIC = _emoji("card_5_static", devbird=1580697189305294979, songbird=1586869999673413722)
CARD_6_STATIC = _emoji("card_6_static", devbird=1580697191075287232, songbird=1586870006174453780)
CARD_7_STATIC = _emoji("card_7_static", devbird=1580697192929173595, songbird=1586870010679394454)
CARD_8_STATIC = _emoji("card_8_static", devbird=1580697195299217538, songbird=1586870015439806535)
CARD_9_STATIC = _emoji("card_9_static", devbird=1580697197337641072, songbird=1586870019168669886)
CARD_10_STATIC = _emoji("card_10_static", devbird=1580697199770345543, songbird=1586870023568363590)
CARD_J_STATIC = _emoji("card_j_static", devbird=1580697202886705275, songbird=1586870148600438834)
CARD_Q_STATIC = _emoji("card_q_static", devbird=1580697207009706195, songbird=1586870156771070063)
CARD_K_STATIC = _emoji("card_k_static", devbird=1580697205017288786, songbird=1586870153008906281)
CARD_BACK_STATIC = _emoji("card_back_static", devbird=1580698723367919817, songbird=1586870341740007607)
CARD_JOKER_STATIC = _emoji("card_joker_static", devbird=1586872892736671965, songbird=1586872708614848753)

PORTAU_SLOT_EMPTY = _emoji("portau_slot_empty", devbird=1586872911166177370, songbird=1586872718878310410)
PORTAU_SLOT_4 = _emoji("portau_slot_4", devbird=1586872898260443289, songbird=1586872715027939348)
PORTAU_SLOT_7 = _emoji("portau_slot_7", devbird=1586872909404831916, songbird=1586872717066371183)
PORTAU_LOGO = _emoji("portau_logo", devbird=1586872896351899659, songbird=1586872712243060908)

TURN_ARROW = _emoji("turn_arrow", devbird=1587103391858036877, songbird=1587103538574663844, animated=True)
