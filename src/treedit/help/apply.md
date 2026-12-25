treedit apply runs many edits as one. All are saved, or none.

    treedit apply --with edits.txt --dry-run
    treedit apply --with edits.txt --check "pytest -q"

A script has a line === COMMAND ... for each edit, with its new text under it:

    === body app.py Build.run
    for page in self.pages:
        page.write()
    === rename app.py helper assist --across src tests
    === swap app.py Build.stop
    timeout = 1
    =======
    timeout = 5

Above ======= stands the old text, exactly as it is there, and below it the new.

--dry-run, --check, --also, --allow-problems and --json go after treedit apply, not on these lines.

A later edit sees what the earlier ones did. Syntax is checked after each edit, so treedit can say which
one was wrong; the other checks look at the end result. When the new text itself has a line that starts
with ===, choose another mark:

    treedit apply --with edits.txt --mark @@
