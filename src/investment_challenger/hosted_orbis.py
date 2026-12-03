"""Install the verified Orbis master in the server's non-public storage."""
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

import streamlit as st

HOSTED_MASTER = Path(__file__).resolve().parents[2]/'outputs'/'hosted-orbis'/'orbis-master.csv'
VERIFIED_SHA256 = '35e3df2d425d6a9fc32e682c1fdda729fd2cf8e880c91d1ee7f017e996ef5379'


def runs_on_localhost():
    return st.get_option('server.address') in ('127.0.0.1','localhost','::1')


def install_master(source, destination):
    """Check that the upload is the exact reviewed input before replacing the active source."""
    destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent,delete=False) as pending:
        path = Path(pending.name)
        try:
            source.seek(0)
            copyfileobj(source,pending)
            pending.flush()
            with path.open('rb') as raw:
                if file_digest(raw,'sha256').hexdigest() != VERIFIED_SHA256:
                    raise ValueError('Choose the original verified Orbis master CSV.')
            path.replace(destination)
        finally:
            path.unlink(missing_ok=True)
