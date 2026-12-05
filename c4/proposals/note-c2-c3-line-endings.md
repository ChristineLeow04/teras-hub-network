I've added a `.gitattributes` (branch c1-c4) that forces LF line endings for .sh/.env/.py/.yang/.yaml files, because our CRLF checkouts on Windows break the scripts in Alpine (`set: illegal option -`).
After it reaches main and you pull, commit or stash your work, then run once in your clone: `git rm --cached -r -q . && git reset --hard` (this discards uncommitted changes).
Nothing changes in Git, because the files are already stored as LF; only your local copies get fixed. I tested it: `setup_underlay.sh` works and `test_topology.sh` passes 30/30.
