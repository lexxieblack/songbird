"""How-to-play text, one page per game kind. Data only; the UI lives in ui/games/help.py."""

from songbird.games.daily import DAILY_KIND

PAGES: dict[str, str] = {
    "connect4": (
        "**Goal** — line up four discs before your opponent.\n\n"
        "**How it plays** — one shared board. Pick a column and your disc falls to the lowest free cell. "
        "Turns alternate and the board is public, so watch what your opponent is building.\n\n"
        "**To win** — four in a row horizontally, vertically, or diagonally. A full board with no line is a draw. "
        "Resigning forfeits your stake."
    ),
    "battleship": (
        "**Goal** — sink the other player's whole fleet.\n\n"
        "**Fleet** — carrier 5, battleship 4, cruiser 3, submarine 3, destroyer 2, on a 10×10 grid with columns A–J "
        "and rows 1–10. Ships never touch, even at a corner.\n\n"
        "**How it plays** — each player places a secret fleet, then you alternate shots. Pick a column and a row and "
        "press Fire; the result is public: miss, hit, or sunk. Your own fleet grid stays private.\n\n"
        "**To win** — sink all five enemy ships. A hit stays hit, and you never see an unhit ship."
    ),
    "blackjack": (
        "**Goal** — beat the dealer without going over 21.\n\n"
        "**Cards** — numbered cards are face value, face cards are 10, and an ace is 1 or 11. The dealer stands on "
        "every 17.\n\n"
        "**Your turn** — Hit for another card, Stand to lock your hand, or Double on your first two cards to double "
        "the stake and take exactly one more card. No split or insurance.\n\n"
        "**Payouts** — a blackjack pays 3:2, a normal win pays even money, and a tie pushes. This is a house game: "
        "your stake leaves the balance when you deal."
    ),
    "deathroll": (
        "**Goal** — make your opponent roll a 1.\n\n"
        "**How it plays** — both players stake the same wager. The first roll goes from 1 to the wager; whatever it "
        "lands on becomes the new ceiling, and the other player rolls from 1 to that number. Turns alternate and the "
        "range shrinks every roll.\n\n"
        "**To win** — the first 1 loses on the spot and forfeits their stake. Rolling the current ceiling is legal and "
        "just passes the turn. There are no draws."
    ),
    "deathroll_free": (
        "**Goal** — make your opponent roll a 1.\n\n"
        "**How it plays** — a free table with no eddies at stake. The host picks the opening ceiling; the first roll "
        "goes from 1 to that ceiling and becomes the new ceiling, then turns alternate and the range shrinks.\n\n"
        "**To win** — the first 1 loses. Rolling the current ceiling is legal and just passes the turn."
    ),
    "hangman": (
        "**Goal** — guess the secret word before the figure is complete.\n\n"
        "**How it plays** — pick one letter at a time. A correct letter reveals every place it appears; a wrong "
        "letter costs a life. Repeating a letter is rejected and costs nothing.\n\n"
        "**To win** — reveal the whole word. Too many wrong letters ends the round. Free to play, no stake."
    ),
    "portau": (
        "**Goal** — score more points than your opponent across Portau's 13-slot board.\n\n"
        "**How it plays** — hands are open: both players see four cards each. Ranks run A to K; a card only "
        "fits its own rank's slot, while a Joker fits anywhere and scores like that slot. The opening card "
        "fills its rank's slot and the first player is random. Placing at an edge scores 2, between two "
        "cards at uneven distances scores 4, and at the exact midpoint scores 7.\n\n"
        "**Your turn** — play one card, then draw back to four. Before playing you may spend 1 point to trade "
        "a hand card for the top of the deck (a card drawn that way cannot be traded again that turn), up to "
        "4 trades per match. Playing the real card into a Joker's slot steals the Joker for 0 points and ends "
        "your turn without a draw. If you have no playable card, discard your hand and draw four new cards; "
        "your turn ends.\n\n"
        "**To win** — the match ends when all 13 slots are filled. The higher score wins and ties are draws. "
        "Unrated; the host sets a wager or enters 0 for a free match."
    ),
    "portau_solo": (
        "**Goal** — beat the bot at Portau.\n\n"
        "**How it plays** — the same open-hand rules as two-player Portau: four cards each, A to K slots, "
        "one opening card from the deck, and a random first player. The bot uses the full rules, including "
        "trades, Joker steals, and discarding when stuck.\n\n"
        "**Scoring** — 2 at an edge, 4 between cards at uneven distances, and 7 at the exact midpoint. Empty "
        "slots glow dimly for 4 points and brightly for 7 points. A Joker scores like the slot it fills.\n\n"
        "**To win** — the board fills after 13 cards; the higher score wins and ties are draws. Free practice: "
        "no stake and no rating."
    ),
    "tictactoe": (
        "**Goal** — three in a row.\n\n"
        "**How it plays** — a 3×3 board. X moves first and turns alternate; click an empty cell to place your mark.\n\n"
        "**To win** — a line horizontally, vertically, or diagonally. A full board is a draw. Resigning forfeits your "
        "stake. This table is unrated, so only your record moves."
    ),
    "tictactoe_solo": (
        "**Goal** — beat the bot at three in a row.\n\n"
        "**How it plays** — you are X and always move first; each click places your mark and the bot answers. The bot "
        "takes a win when it sees one, blocks your line when it can, and otherwise picks at random.\n\n"
        "**To win** — a line horizontally, vertically, or diagonally. Free practice: no stake, no rating, and the "
        "board expires when it is left alone."
    ),
    DAILY_KIND: (
        "**Goal** — find the five-letter word in six guesses.\n\n"
        "**How it plays** — one word per UTC day, the same for everyone. Type a guess and press Enter. Green is the "
        "right letter in the right place, yellow is in the word but elsewhere, and grey is not in the word.\n\n"
        "**To win** — solve it within six guesses to keep your streak and earn the streak bonus. A miss ends today's "
        "puzzle and resets the streak."
    ),
}

FOOTER = (
    "-# **Eddies** are play money with no real value. Wagers are escrowed when a table starts and settled when it "
    "ends; resigning forfeits your stake. Rated tables move your server and global Elo, unrated tables only record "
    "wins, losses, and draws."
)
