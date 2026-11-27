# Internals reference

Every module in the package, private ones included, documented from its
docstrings. These are implementation details: they can change in any
release without notice, so build against the {doc}`api` instead. They're
here for contributors. The pages are generated at build time by walking the
package, so a new module appears here on the next build. During the 1.0
rewrite the package has no private modules yet, so this list starts empty.

% The reference/* toctree is removed while the package has no private
% modules: an empty glob fails the -W build. Restore it with stage 1:
% a {toctree} with :maxdepth: 1, :glob:, and the entry reference/*.
