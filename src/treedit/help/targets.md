A target names one part of a file.

    treedit show app.py Build.run              a name: functions, classes, variables of a module or class
    treedit show app.py run                    the end of a name, when only one part ends so
    treedit show app.py 42                     the innermost part on line 42
    treedit show app.py 40-44                  these lines
    treedit show app.py ""                     the whole file
    treedit show app.py "//call[@function='helper']"     what an XPath selects (treedit help xpath)

treedit outline FILE lists the names. When a target fits several parts, treedit lists them with their
lines, and a line number says which one you mean.

FILES can be a folder or a quoted pattern. The part is then looked for in all files, and has to be in
one of them only:

    treedit show src Build.run
    treedit search "src/**/*.py" "TODO"
