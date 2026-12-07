"""Researcher-managed case assignments stored beside the local evaluations."""
from hashlib import sha256
from pathlib import Path
from secrets import compare_digest, token_hex
import os
import sqlite3

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from .expert_ui import store
from .hosted_orbis import HOSTED_MASTER, install_master, runs_on_localhost

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples'
CASES = {letter: EXAMPLES / f'fictional-case-{letter.lower()}.xlsx' for letter in ('A','B')}


def assignments(db, expert):
    with sqlite3.connect(db.path) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS participants (token TEXT PRIMARY KEY, label TEXT NOT NULL, cases TEXT NOT NULL)')
        record = conn.execute('SELECT cases FROM participants WHERE token=?', (expert,)).fetchone()
    return tuple(record[0]) if record else None


def case_digests(letters):
    return {sha256(CASES[letter].read_bytes()).hexdigest():letter for letter in letters}


def admin_page():
    st.header('Research administration')
    key = os.environ.get('IC_ADMIN_KEY')
    if not key:
        try:
            key = st.secrets.get('IC_ADMIN_KEY')
        except StreamlitSecretNotFoundError:
            pass
    if not key:
        st.info('Set IC_ADMIN_KEY in the server environment or Streamlit app secrets to enable researcher administration.')
        return
    supplied = st.text_input('Administrator key',type='password')
    if not compare_digest(supplied.encode(),key.encode()):
        return
    if not runs_on_localhost():
        with st.expander('Publish named Orbis peers'):
            st.caption('Publishing makes company names and the peer financial columns visible to visitors in Stage 2.')
            if HOSTED_MASTER.is_file():
                st.success('The verified Orbis master is active.')
            upload = st.file_uploader('Original Orbis master CSV',type=['csv'])
            if st.button('Publish named peers',disabled=upload is None):
                if upload is None:
                    st.error('Choose the original verified Orbis master CSV.')
                else:
                    try:
                        install_master(upload,HOSTED_MASTER)
                    except (OSError,ValueError):
                        st.error('Could not install this file. Check that it is the original verified Orbis master CSV.')
                    else:
                        st.success('Named peers are active for qualifying cohorts in Stage 2.')
    db = store()
    assignments(db, '')
    with st.form('new-participant',clear_on_submit=True):
        label = st.text_input('Participant label', placeholder='Practitioner 1')
        letters = st.multiselect('Assign cases', list(CASES), default=list(CASES))
        if st.form_submit_button('Generate participant link'):
            if not label.strip() or not letters:
                st.error('Enter a participant label and assign at least one case.')
            else:
                with sqlite3.connect(db.path) as conn:
                    conn.execute('INSERT INTO participants VALUES (?,?,?)',(token_hex(16),label.strip(),''.join(letters)))
    base = os.environ.get('IC_APP_URL','http://127.0.0.1:8501').rstrip('/')
    with sqlite3.connect(db.path) as conn:
        participants = conn.execute('SELECT token,label,cases FROM participants ORDER BY rowid').fetchall()
    for token,label,letters in participants:
        st.subheader(label)
        st.code(f'{base}/?mode=evaluation&expert={token}')
        status = [{'Case':letter,'Stage 1':db.load(token,digest,1) is not None,
                   'Stage 2':db.load(token,digest,2) is not None,
                   'Stage 3':db.load(token,digest,3) is not None or db.final_feedback(token,digest) is not None,
                   'Stage 4':db.final_feedback(token,digest) is not None}
                  for digest,letter in case_digests(letters).items()]
        st.dataframe(status,hide_index=True)
        st.caption('All assigned cases complete' if all(row['Stage 4'] for row in status) else 'Assessments outstanding')
