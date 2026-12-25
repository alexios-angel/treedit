C and C++, read by the compiler's own library. They need the extra: treedit[c].

    treedit outline app.cpp
    treedit body app.cpp shop::Box::run --new "return 0;"
    treedit body app.c LIMIT --new 4                     the value of a macro, a variable or a constant
    treedit import app.c "#include <stdio.h>"
    treedit rename util.h push shift --across src        what the compiler ties to that declaration
    treedit xpath app.c "//call_expr[@name='printf']"

A name that a declaration and its definition share means the definition. A rename takes both, a class
with its constructors, a virtual method with its overrides, and all functions that share the name.

The flags come from the nearest compile_commands.json (also in build/) or compile_flags.txt, else the
newest standard is used. When a header is not found, give its folder with -I in compile_flags.txt.
A name that does not exist can still be saved: build with --check to find it.
