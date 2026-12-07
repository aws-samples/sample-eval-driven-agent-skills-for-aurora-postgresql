"""Atomic runner-local lease, interoperable with the earlier bridge controller."""

import shlex

SCRIPT = """
import pathlib,sys
root,owner,action=sys.argv[1:]
lease=pathlib.Path(root)/'controller-lease'
identity=lease/'owner'
if action=='acquire':
    lease.mkdir(mode=0o700)
    identity.write_text(owner+'\\n')
elif action=='check':
    if identity.read_text().strip()!=owner: raise RuntimeError('Runner lease belongs to another owner')
elif action=='release':
    if lease.exists():
        if identity.read_text().strip()!=owner: raise RuntimeError('Cannot release another owner')
        identity.unlink()
        lease.rmdir()
else: raise ValueError('Unknown lease operation')
print('runner lease '+action+' completed')
"""


def command(root: str, owner: str, action: str) -> str:
    return "python3 -c " + " ".join(shlex.quote(value) for value in (SCRIPT, root, owner, action))
