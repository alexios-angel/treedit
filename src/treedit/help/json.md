Every command has --json. It prints one object and nothing else on standard output.

    treedit outline src --json
    treedit body app.py run --new "pass" --dry-run --json

    ok         true or false; the exit code says the same
    error      why it failed, when it did
    warnings   such as files of a folder that were left out
    results    what a looking command found: a list of objects, with file and line
    changed    for each changed file: file, diff, and parts (name, kind, how: added, removed, changed)
    moved      files with another path: from, to
    notes      what a person should look at
    saved      the files that were written
    dry_run    whether it was only shown
