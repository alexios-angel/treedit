JavaScript, TypeScript, CSS, SCSS, HTML and XML. They need the extra: treedit[web].

    treedit body app.ts Build.run --new "return 0;"
    treedit rename app.ts helper assist --across src     through import and export
    treedit rename app.ts main.count total               a parameter or local of main

A path in a style sheet or a page has " / " between its names:

    treedit body site.css ".card / color" --new blue     a declaration in a rule
    treedit append site.css .card --new "margin: 0;"
    treedit body page.html "#menu / li[2]" --new "New"   the second li in the element with this id
    treedit replace page.html "//img[1]/@src" --new b.png     the value of an attribute

In CSS and HTML a name has the mark that says what it is: .class #id --property, and in SCSS also
$variable %placeholder @mixin @function. Write -- before a name that starts with a dash:

    treedit rename site.css .card .panel --across .
    treedit refs site.css -- --gap
