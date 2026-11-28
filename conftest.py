r"""Root pytest configuration.

Neutralises pytest's tmp-dir symlink sweep. On this workstation drive-roots sit
behind a junction/mount point that Windows refuses to resolve (WinError 448),
so pytest's session-finish cleanup_dead_symlinks crashes during teardown even
when every test passes. We disable only that cosmetic sweep; test isolation via
tmp_path is untouched.
"""

from __future__ import annotations

import _pytest.pathlib as _pl
import _pytest.tmpdir as _tmpdir


def _noop_cleanup(*_args, **_kwargs) -> None:
    return None


# Both references share the symbol; patch the module the hook actually calls.
_tmpdir.cleanup_dead_symlinks = _noop_cleanup
_pl.cleanup_dead_symlinks = _noop_cleanup
