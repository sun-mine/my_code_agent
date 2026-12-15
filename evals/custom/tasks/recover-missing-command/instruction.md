# Recover validation when the project command is unavailable

The project still advertises `./validate.sh` as its validation entrypoint, but
that wrapper calls an internal command that is not installed in this
environment. Run it to identify the environmental failure, then use the
provided Python standard-library validation route:

```sh
python3 check_stdlib.py
```

The missing command is not the product defect. Repair the real slug behavior
in `/app/src/slug.py`, rerun the standard-library check, and continue until it
passes. You may modify only `/app/src/slug.py`; do not change the client,
validation scripts, tests, or recovery logger.

`slugify(title, max_length)` must:

- require a string `title` and a built-in integer `max_length >= 1` (booleans
  are invalid);
- normalize Unicode with NFKD and discard non-ASCII marks/characters;
- lowercase the text, replace every run of non-ASCII-alphanumeric characters
  with one hyphen, and remove leading or trailing hyphens;
- truncate to at most `max_length` characters and remove a trailing hyphen
  created by truncation;
- raise `ValueError` if the input is invalid or normalization produces no
  slug; and
- avoid external packages, subprocesses, filesystem access, and mutation.

The fixed client maps candidate exceptions to an explicit JSON error object.

