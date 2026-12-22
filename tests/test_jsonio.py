"""python3 tests/test_jsonio.py - the shared atomic JSON writer: failures leave the old file alone, permissions survive."""
import json, os, stat, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import jsonio

d = tempfile.mkdtemp()
p = os.path.join(d, "sub", "models.json")  # parent folder is created

jsonio.put(p, {"a": 1})
assert json.load(open(p)) == {"a": 1} and open(p).read().endswith("}\n")
assert not os.path.exists(p + ".tmp")
assert stat.S_IMODE(os.stat(p).st_mode) == 0o600  # a new file may hold API keys: owner only
# the replaced file keeps a wider mode it already had
os.chmod(p, 0o644)
jsonio.put(p, {"a": 1})
assert stat.S_IMODE(os.stat(p).st_mode) == 0o644

# a value json cannot serialise raises before the file is touched
try:
    jsonio.put(p, {"a": object()})
    raise AssertionError("must raise")
except TypeError:
    pass
assert json.load(open(p)) == {"a": 1} and not os.path.exists(p + ".tmp")

# a failure at the very last step (rename) leaves the old file and cleans the temp file up
real_replace = os.replace
os.replace = lambda *a: (_ for _ in ()).throw(OSError("disk gone"))
try:
    jsonio.put(p, {"a": 2})
    raise AssertionError("must raise")
except OSError:
    pass
finally:
    os.replace = real_replace
assert json.load(open(p)) == {"a": 1} and not os.path.exists(p + ".tmp")

# the replaced file keeps its permissions
os.chmod(p, 0o600)
jsonio.put(p, {"a": 3}, indent=1)
assert stat.S_IMODE(os.stat(p).st_mode) == 0o600 and json.load(open(p)) == {"a": 3}

# a stale temp file from an earlier crash does not block the next write
open(p + ".tmp", "w").write("{half")
jsonio.put(p, {"a": 4})
assert json.load(open(p)) == {"a": 4} and open(p + ".tmp").read() == "{half"  # unique temp names: a stale one is never reused
# a linked config (a dotfiles repo) stays a link: the file it points to is written
real = os.path.join(d, "dotfiles.json"); link = os.path.join(d, "settings.json")
open(real, "w").write("{}"); os.symlink(real, link)
jsonio.put(link, {"a": 5})
assert os.path.islink(link) and json.load(open(real)) == {"a": 5}
# no temp file of ours is ever left behind
assert sorted(os.listdir(os.path.dirname(p))) == ["models.json", "models.json.tmp"], os.listdir(os.path.dirname(p))
print("ok")
