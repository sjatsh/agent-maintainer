# Contributing

Edit the shared instructions in kit/. Keep the portable workflow readable without tools. Limit Python dependencies to the standard library on Python 3.9 or newer. Keep repository content and examples in English. Never include credentials, private source code or customer logs.

```sh
python3 portable.py
python3 -m unittest discover -s tests -v
git diff --check
```

Test preview and installation on a separate temporary project. Preserve local changes. Check that reinstallation is idempotent and conflicts fail before writes. Files are written individually. Inspect partial changes after an I/O failure.

Use artificial inputs and fake model adapters for deterministic tests. Keep live GitHub, model, real project and delivery evidence separate. Do not publish trial data without permission. Describe expected side effects, commands, failures and gaps in your review.
