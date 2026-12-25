An XPath selects by what things are and where they stand. It is a target too.

    treedit tree app.py main                             the elements and attributes to choose from
    treedit xpath src "//call[@function='print']"        every call of print
    treedit xpath src "count(//class_definition)"        a value for each file
    treedit search src "old" --at "//string"             search inside what it selects
    treedit replace app.py "//call[@function='print']" --all --new "pass"

For a language with a grammar the elements are the nodes of its syntax tree. A child of one word is an
attribute too. For HTML and XML they are the elements of the file, and @href is the place of a value.
For other files they are the parts: //key[@name='port'].

Regular expressions work with re: as in //function_definition[re:test(@name, '^test_')].
