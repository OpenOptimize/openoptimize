# Background word frequencies

`en_1grams.tsv` lists the 10,000 most frequent English words in books
published 2010 to 2019, with their counts. The brief builder uses it to tell
everyday words ("time", "make", "people") from words that are particular to a
topic. A word that is not in the list is treated as rare.

Source: the English 1-gram list from
[orgtre/google-books-ngram-frequency](https://github.com/orgtre/google-books-ngram-frequency),
derived from the Google Books Ngram Corpus (version 20200217). Both are
licensed under [Creative Commons Attribution 3.0 Unported](https://creativecommons.org/licenses/by/3.0/).
The file here is unchanged apart from lower-casing, dropping the cumulative
share column and adding a first line with the estimated corpus total.

# Place names

`places.txt` lists countries, states and larger cities, one per line. A term
that is only one of these names is left out of a brief. It was written by
hand for this project and is MIT licensed like the rest of the core. Add a
name when a brief shows a bare place as a term; leave out names that are
also everyday words.
