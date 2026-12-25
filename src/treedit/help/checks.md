A check compares the files as they were with what they would be. Only a new mistake stops an edit.

    treedit body app.py run --new "return x" --allow-problems      save it anyway
    treedit body app.py clamp --new "return a" --also same-behavior
    treedit body app.py run --new "return 1" --check "pytest -q"   a command of your own

A check that fails itself stops the edit as well. Switch it off below, or use --allow-problems.

Settings are in the nearest pyproject.toml:

    [tool.treedit.checks]
    duplicates = false
    servers = { kinds = ["python"] }
    semgrep = { rules = ["rules.yaml"] }

The checks there are:
