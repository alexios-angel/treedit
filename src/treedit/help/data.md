JSON, TOML and Markdown. Nothing else in the file changes, comments included.

    treedit show settings.toml server.port
    treedit body settings.toml server.port --new 9090
    treedit append settings.toml server --new "user = 'web'"
    treedit body package.json scripts.test --new '"bun test"'
    treedit append package.json scripts --new '"lint": "eslint ."'
    treedit body data.json users.0.name --new '"Kim"'

A name with a dot in it stands in quotes: '"a.b".c'. Comments are allowed in .jsonc and tsconfig.json.

A section of a Markdown file goes from its heading to the next one of the same level:

    treedit body README.md Install --new "Run the installer."
    treedit show README.md "Use / From Python"           headings with " / " between them
    treedit insert-after README.md Install --new "## Update"
