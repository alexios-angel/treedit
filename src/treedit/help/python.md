Python files (.py .pyi .pyw) by function, class, and variable of a module or class.

    treedit body app.py Build.run --new "return 0"       new contents; the docstring stays
    treedit doc app.py Build.run "Build it."             the docstring; "" names the module itself
    treedit import app.py "from pathlib import Path"     joins an import of the same module

Names are followed through imports, objects and keyword arguments:

    treedit refs app.py Build.run --across src tests
    treedit rename app.py Build.run start --across src tests
    treedit rename app.py main.count total               a parameter or local of main

Parts and files move with their imports:

    treedit move app.py helper tools.py --across src
    treedit move app.py Build.run tools.py --into Runner
    treedit relocate src/app/core.py src/app/engine.py --across src tests
    treedit repoint src app.old.Client app.net.Client    use another name; what defines it stays
    treedit repoint src os.getcwd pathlib:Path.cwd       a colon ends the name of the module

Without --across only the named file is searched, and treedit says so. What cannot be shown to keep the
meaning is refused with the reason, such as a move that makes two modules import each other.

Not followed: names in strings (except in import_module and the like), getattr, and modules that change
themselves when they run. treedit lists where the old word is still written.
