# Daily transmission word lists

Both files are plain text, one lowercase five-letter word per line.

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
