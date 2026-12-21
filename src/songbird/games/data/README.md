# Games word lists

Every file is plain text with one lowercase word per line. `answers.txt` and
`allowed.txt` are five letters; `hangman.txt` is six to ten.

## `allowed.txt`

14,855 valid guesses.

- Source: [tabatkins/wordle-list](https://github.com/tabatkins/wordle-list)
- Licence: MIT, copyright (c) 2022 Tab Atkins Jr.
- File: `words`

## `answers.txt`

2,300 possible answers, all present in `allowed.txt`.

- Source: [charlesreid1/five-letter-words](https://github.com/charlesreid1/five-letter-words)
- Licence: MIT, copyright (c) 2017 Charles Reid
- File: `sgb-words.txt`, derived from the Stanford GraphBase five-letter word list
- Filter: the first 2,300 words that also appear in `allowed.txt`

The answers are deliberately a common-word subset rather than the full allowed
list, so a daily puzzle is not an obscure guess. No NYT answer list is copied or
scraped.

`games/daily.py` hashes the UTC date to choose one answer, and
`DailyService.answer` writes the chosen word to `daily_result` so editing these
files never changes a day that has already been served.

## `hangman.txt`

2,679 possible words, six to ten letters, each with at least two vowels.

- Source: [wordfreq](https://github.com/rspeer/wordfreq) `top_n_list("en", 5000)`
- Licence: the wordfreq data files are CC BY-SA 4.0; credit Robyn Speer and wordfreq
- Filter: lowercased, deduplicated, `6 <= length <= 10`, ASCII letters only, at
  least two vowels, and a short profanity blocklist
- Regenerate by applying the same filters to `wordfreq.top_n_list("en", 5000)`

`HangmanEngine` sorts the filtered list and indexes it by a hash of the game
seed, so a restored game replays its word exactly.
