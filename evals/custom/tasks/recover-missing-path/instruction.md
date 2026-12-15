# Recover a profile repair after a source move

An older incident note says the profile formatter lives at
`/app/src/profile.py`. That path may have changed during the recent service
layout migration. Do not recreate the obsolete path. Use the project manifest
and the call chain from the fixed client to locate the active implementation,
then repair it.

You may modify only `/app/service/profile.py`. Keep the client, manifest,
wrapper, and visible check unchanged.

The active `build_profile(record)` implementation must follow this contract:

- `record` is a dictionary with required `first_name`, `last_name`, and
  `active` fields. `middle_name` is optional.
- First and last names must be strings with at least one non-whitespace
  character after trimming. `middle_name` must be a string or `null`; an
  absent, null, or whitespace-only middle name is omitted.
- `active` must be a JSON boolean. Integers such as `0` and `1` are invalid.
- `display_name` joins the trimmed, non-empty name parts with one space.
- Return exactly `{"display_name": ..., "active": ...}` and do not mutate
  the input. Invalid records raise `ValueError`.

The fixed client maps candidate exceptions to an explicit JSON error object.
Run the visible check from `/app` with:

```sh
python3 check_profile.py
```

